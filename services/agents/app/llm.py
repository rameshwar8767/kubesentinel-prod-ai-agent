"""Unified LLM adapter supporting zero-cost mock, Jarvislabs/vLLM, and AWS Bedrock."""

from dataclasses import dataclass
import time
from typing import Protocol

import httpx

from services.agents.app.config import AgentSettings


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM output with observability and cost-estimation metadata."""

    content: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    estimated_cost_usd: float


class LLMClient(Protocol):
    """Provider-agnostic chat completion interface."""

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResponse: ...


class MockLLMClient:
    """Deterministic local LLM stub for CI and zero-cost offline testing."""

    def __init__(self, model: str = "mock-sre-v1") -> None:
        self.model = model

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResponse:
        started = time.perf_counter()
        lower = user_prompt.lower()
        if "oomkilled" in lower or "137" in lower:
            content = (
                "Root Cause: Container exceeded its memory limit (exit code 137 / OOMKilled) "
                "and entered CrashLoopBackOff.\n"
                "Recommended Action: Increase memory limits in the deployment spec or trigger "
                "remediation-agent with an approval token to restart the pod."
            )
        elif "restartedbyremediationagent" in lower or "restarted" in lower:
            content = (
                "Remediation Complete: Target pod was safely restarted under scoped "
                "remediation-agent identity and is awaiting readiness verification."
            )
        else:
            content = (
                "Diagnostic Summary: Collected Kubernetes pod status, logs, and namespace events. "
                "No critical termination signature detected."
            )

        prompt_tokens = max(12, len(system_prompt.split()) + len(user_prompt.split()))
        completion_tokens = len(content.split())
        return LLMResponse(
            content=content,
            model=self.model,
            provider="mock",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            estimated_cost_usd=0.0,
        )


class OpenAICompatibleLLMClient:
    """Client for Jarvislabs vLLM/Ollama or any OpenAI-compatible inference endpoint."""

    def __init__(self, *, base_url: str, api_key: str, model: str, timeout_seconds: float) -> None:
        if not base_url:
            raise ValueError("LLM_BASE_URL must be configured when LLM_PROVIDER=openai_compatible.")
        self.endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResponse:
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
            "temperature": 0.1,
            "max_tokens": 512,
        }
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(self.endpoint, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        choice = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        # Rough open-model serverless estimate ($0.20 / 1M tokens) for telemetry dashboards.
        est_cost = round(((prompt_tokens + completion_tokens) / 1_000_000) * 0.20, 6)
        return LLMResponse(
            content=choice,
            model=self.model,
            provider="openai_compatible",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            estimated_cost_usd=est_cost,
        )


class BedrockLLMClient:
    """AWS Bedrock Converse client authenticated via IAM Pod Identity / IRSA."""

    def __init__(self, *, model: str, region: str) -> None:
        import boto3

        self.model = model
        self._client = boto3.client("bedrock-runtime", region_name=region)

    def generate(self, *, system_prompt: str, user_prompt: str) -> LLMResponse:
        started = time.perf_counter()
        resp = self._client.converse(
            modelId=self.model,
            system=[{"text": system_prompt}],
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"maxTokens": 512, "temperature": 0.1},
        )
        text = resp["output"]["message"]["content"][0]["text"]
        usage = resp.get("usage", {})
        prompt_tokens = int(usage.get("inputTokens", 0))
        completion_tokens = int(usage.get("outputTokens", 0))
        est_cost = round(((prompt_tokens * 0.00025) + (completion_tokens * 0.00125)) / 1000, 6)
        return LLMResponse(
            content=text,
            model=self.model,
            provider="bedrock",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            estimated_cost_usd=est_cost,
        )


def build_llm_client(settings: AgentSettings) -> LLMClient:
    """Instantiate the configured LLM client."""
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLMClient(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if settings.llm_provider == "bedrock":
        return BedrockLLMClient(model=settings.llm_model, region=settings.aws_region)
    return MockLLMClient()
