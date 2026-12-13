"""Tests for LangGraph agents, LLM adapters, and pod identity isolation."""

from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest

from services.agents.app import main as agents_main
from services.agents.app.config import AgentSettings, get_agent_settings
from services.agents.app.llm import OpenAICompatibleLLMClient
from services.mcp_server.app import main as mcp_main
from services.mcp_server.app.k8s_client import SimulatedK8sBackend
from services.rag_indexer.app import main as rag_main


@pytest.fixture()
def agents_client() -> TestClient:
    mcp_main._backend = SimulatedK8sBackend()
    rag_main._rag_service = None
    agents_main._http_client_override = TestClient(mcp_main.app)
    agents_main._rag_http_client_override = TestClient(rag_main.app)
    try:
        yield TestClient(agents_main.app)
    finally:
        agents_main._http_client_override = None
        agents_main._rag_http_client_override = None
        agents_main.app.dependency_overrides.clear()


def test_triage_graph_diagnoses_oomkilled_pod(agents_client: TestClient) -> None:
    resp = agents_client.post(
        "/api/v1/agents/triage",
        json={
            "request_id": "req-triage-1",
            "caller_user": "sre-viewer",
            "caller_role": "viewer",
            "namespace": "demo-workloads",
            "pod_name": "checkout-api",
            "prompt": "Why is checkout-api crashing?",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["agent_identity"] == "triage-agent"
    assert "OOMKilled" in body["summary"]
    assert body["tool_calls"] == ["get_pod_status", "get_pod_logs", "list_namespace_events"]
    assert body["llm_telemetry"]["provider"] == "mock"
    assert body["llm_telemetry"]["prompt_tokens"] > 0
    assert body["rag_telemetry"]["hit_count"] >= 1
    assert "rb-oomkilled-001" in body["rag_telemetry"]["citations"]
    assert body["rag_telemetry"]["rag_degraded"] is False


def test_triage_degrades_gracefully_when_rag_unavailable(agents_client: TestClient) -> None:
    def broken_rag(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("RAG service down", request=request)

    agents_main._rag_http_client_override = httpx.Client(transport=httpx.MockTransport(broken_rag))
    resp = agents_client.post(
        "/api/v1/agents/triage",
        json={
            "request_id": "req-triage-degraded",
            "caller_user": "sre-viewer",
            "namespace": "demo-workloads",
            "pod_name": "checkout-api",
            "prompt": "Why is checkout-api crashing?",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "OOMKilled" in body["summary"]
    assert body["rag_telemetry"]["rag_degraded"] is True
    assert body["rag_telemetry"]["hit_count"] == 0


def test_remediation_graph_aborts_without_approval_token(agents_client: TestClient) -> None:
    resp = agents_client.post(
        "/api/v1/agents/remediate",
        json={
            "request_id": "req-rem-1",
            "caller_user": "sre-operator",
            "namespace": "demo-workloads",
            "pod_name": "checkout-api",
            "prompt": "Restart checkout-api",
        },
    )
    assert resp.status_code == 400
    assert "approval_token" in resp.json()["detail"]


def test_pod_identity_isolation_blocks_wrong_endpoint(agents_client: TestClient) -> None:
    agents_main.app.dependency_overrides[get_agent_settings] = lambda: AgentSettings(
        agent_identity="triage-agent"
    )
    resp = agents_client.post(
        "/api/v1/agents/remediate",
        json={
            "request_id": "req-rem-2",
            "caller_user": "sre-operator",
            "namespace": "demo-workloads",
            "pod_name": "checkout-api",
            "prompt": "Restart checkout-api",
            "approval_token": "local-dev-approval-secret-change-in-prod",
        },
    )
    assert resp.status_code == 403


def test_openai_compatible_client_parses_jarvislabs_response() -> None:
    def fake_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Pod OOMKilled at 256Mi limit."}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 15},
            },
        )

    transport = httpx.MockTransport(fake_handler)
    real_client = httpx.Client(transport=transport)
    client = OpenAICompatibleLLMClient(
        base_url="https://jarvislabs.example/v1",
        api_key="test-key",
        model="Qwen/Qwen2.5-7B-Instruct",
        timeout_seconds=10.0,
    )
    with patch("services.agents.app.llm.httpx.Client", return_value=real_client):
        result = client.generate(system_prompt="sys", user_prompt="usr")

    assert result.provider == "openai_compatible"
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 15
    assert "OOMKilled" in result.content
