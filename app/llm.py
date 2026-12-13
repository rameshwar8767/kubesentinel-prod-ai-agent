"""LLM inference client supporting Jarvislabs OpenAI-compatible APIs and offline mock."""

from dataclasses import dataclass
import time
from typing import Protocol

import httpx

from app.config import AppSettings


class LLMInferenceError(RuntimeError):
    """Raised when the upstream LLM provider fails or times out."""


@dataclass(frozen=True)
class LLMResult:
    """Normalized LLM completion output with token and cost telemetry."""

    answer: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    estimated_cost_inr: float


class LLMProvider(Protocol):
    """Interface implemented by all LLM backends."""

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResult: ...


class MockLLMProvider:
    """Zero-cost deterministic LLM used in pytest and offline development."""

    def __init__(self, model: str = "mock-opsdoc-v1") -> None:
        self.model = model

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResult:
        started = time.perf_counter()
        lower = user_prompt.lower()
        if "timeout" in lower or "504" in lower:
            answer = (
                "Based on the engineering docs, HTTP 504/timeouts usually stem from upstream LLM "
                "latency exceeding gateway timeouts or missing connection pooling. Verify "
                "LLM_TIMEOUT_SECONDS, check readiness probes, and inspect upstream latency metrics."
            )
        elif "jarvislabs" in lower or "inference" in lower:
            answer = (
                "OpsDoc Copilot connects to Jarvislabs via an OpenAI-compatible /v1/chat/completions "
                "endpoint configured through JARVISLABS_BASE_URL, JARVISLABS_API_KEY, and JARVISLABS_MODEL."
            )
        elif "health" in lower or "runtime" in lower or "port" in lower:
            answer = (
                "The application listens on port 8000, exposes /healthz for liveness and /readyz for "
                "readiness, and emits structured JSON logs to stdout."
            )
        else:
            answer = (
                "Summary from OpsDoc Copilot (mock mode): Reviewed the retrieved documentation and "
                "runtime diagnostics. Configure LLM_PROVIDER=jarvislabs for live model reasoning."
            )

        prompt_tokens = max(20, len(system_prompt.split()) + len(user_prompt.split()))
        completion_tokens = len(answer.split())
        return LLMResult(
            answer=answer,
            provider="mock",
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            estimated_cost_inr=0.0,
        )


class JarvislabsLLMProvider:
    """Client for Jarvislabs OpenAI-compatible vLLM / Ollama inference endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float,
        max_tokens: int,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not base_url.strip():
            raise LLMInferenceError("JARVISLABS_BASE_URL is not configured.")
        self.endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self._http_client = http_client

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResult:
        started = time.perf_counter()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": self.max_tokens,
        }

        try:
            if self._http_client is not None:
                resp = self._http_client.post(self.endpoint, headers=headers, json=payload)
            else:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(self.endpoint, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            answer = str(data["choices"][0]["message"]["content"]).strip()
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMInferenceError(f"Jarvislabs inference request failed: {exc}") from exc

        usage = data.get("usage", {}) or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        # Rough estimate (~INR 0.02 per 1k tokens) for observability cost dashboards.
        est_inr = round(((prompt_tokens + completion_tokens) / 1000) * 0.02, 6)

        return LLMResult(
            answer=answer,
            provider="jarvislabs",
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            estimated_cost_inr=est_inr,
        )


def build_llm_provider(
    settings: AppSettings,
    http_client: httpx.Client | None = None,
) -> LLMProvider:
    """Instantiate the configured LLM backend."""
    if settings.llm_provider == "jarvislabs":
        return JarvislabsLLMProvider(
            base_url=settings.jarvislabs_base_url,
            api_key=settings.jarvislabs_api_key,
            model=settings.jarvislabs_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_tokens=settings.llm_max_tokens,
            http_client=http_client,
        )
    return MockLLMProvider()
