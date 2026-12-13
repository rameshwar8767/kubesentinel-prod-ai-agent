"""Automated tests for OpsDoc Copilot AI Agent application."""

from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app import main as app_main
from app.config import AppSettings, get_settings
from app.llm import JarvislabsLLMProvider
from app.rag import LocalKnowledgeBase
from app.tools import check_url_health


@pytest.fixture()
def client() -> TestClient:
    """Reset cached KB and metrics for each test."""
    get_settings.cache_clear()
    app_main._kb = None
    app_main._metrics.update(
        {
            "requests_total": 0,
            "requests_failed": 0,
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
            "total_estimated_cost_inr": 0.0,
        }
    )
    return TestClient(app_main.app)


def test_health_and_readiness_ok(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["docs_loaded"] >= 3


def test_readiness_fails_when_jarvislabs_url_missing(client: TestClient) -> None:
    bad_settings = AppSettings(llm_provider="jarvislabs", jarvislabs_base_url="")
    app_main.app.dependency_overrides[get_settings] = lambda: bad_settings
    try:
        resp = client.get("/readyz")
        assert resp.status_code == 503
        assert "JARVISLABS_BASE_URL" in resp.json()["reason"]
    finally:
        app_main.app.dependency_overrides.clear()


def test_readiness_fails_when_docs_empty(client: TestClient, tmp_path: Path) -> None:
    empty_kb = LocalKnowledgeBase(tmp_path)
    empty_kb.load()
    app_main.app.dependency_overrides[app_main.get_knowledge_base] = lambda: empty_kb
    try:
        resp = client.get("/readyz")
        assert resp.status_code == 503
        assert "No Markdown docs" in resp.json()["reason"]
    finally:
        app_main.app.dependency_overrides.clear()


def test_ask_agent_retrieves_docs_and_runs_runtime_tool(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/ask",
        headers={"X-Request-ID": "req-test-001"},
        json={"question": "Why are we seeing API timeout 504 errors and what is runtime status?"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["request_id"] == "req-test-001"
    assert "timeout" in body["answer"].lower()
    assert "search_knowledge_base" in body["tools_used"]
    assert "get_runtime_info" in body["tools_used"]
    assert len(body["sources"]) >= 1
    assert body["usage"]["provider"] == "mock"

    stats = client.get("/api/v1/stats").json()
    assert stats["requests_total"] == 1
    assert stats["requests_failed"] == 0


def test_url_health_tool_rejects_non_http_schemes() -> None:
    settings = AppSettings()
    result = check_url_health("file:///etc/passwd", settings)
    assert result["checked"] is False


def test_jarvislabs_provider_success_and_outage_handling(client: TestClient) -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer jl-secret"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Check JARVISLABS_BASE_URL and timeout."}}],
                "usage": {"prompt_tokens": 95, "completion_tokens": 12},
            },
        )

    ok_provider = JarvislabsLLMProvider(
        base_url="https://jarvislabs.example/v1",
        api_key="jl-secret",
        model="Qwen/Qwen2.5-7B-Instruct",
        timeout_seconds=10.0,
        max_tokens=256,
        http_client=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    app_main.app.dependency_overrides[app_main.get_llm] = lambda: ok_provider
    try:
        resp = client.post("/api/v1/ask", json={"question": "How does Jarvislabs work?"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["usage"]["provider"] == "jarvislabs"
        assert data["usage"]["prompt_tokens"] == 95
        assert data["usage"]["estimated_cost_inr"] > 0
    finally:
        app_main.app.dependency_overrides.clear()

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="GPU instance paused")

    failing_provider = JarvislabsLLMProvider(
        base_url="https://jarvislabs.example/v1",
        api_key="jl-secret",
        model="Qwen/Qwen2.5-7B-Instruct",
        timeout_seconds=10.0,
        max_tokens=256,
        http_client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
    )
    app_main.app.dependency_overrides[app_main.get_llm] = lambda: failing_provider
    try:
        err = client.post("/api/v1/ask", json={"question": "Hello?"})
        assert err.status_code == 502
        assert "Jarvislabs inference request failed" in err.json()["detail"]
    finally:
        app_main.app.dependency_overrides.clear()
