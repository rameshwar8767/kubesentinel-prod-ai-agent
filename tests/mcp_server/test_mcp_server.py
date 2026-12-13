"""Security and tool-attribution tests for the KubeSentinel MCP Server."""

import json
import logging

from fastapi.testclient import TestClient
import pytest

from services.mcp_server.app import main as mcp_main
from services.mcp_server.app.k8s_client import SimulatedK8sBackend


@pytest.fixture()
def mcp_client() -> TestClient:
    mcp_main._backend = SimulatedK8sBackend()
    return TestClient(mcp_main.app)


def test_triage_agent_only_sees_read_tools(mcp_client: TestClient) -> None:
    resp = mcp_client.post(
        "/mcp",
        headers={"X-Agent-Identity": "triage-agent"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert resp.status_code == 200
    names = {tool["name"] for tool in resp.json()["result"]["tools"]}
    assert names == {"get_pod_status", "get_pod_logs", "list_namespace_events"}


def test_triage_agent_blocked_from_restart_pod(
    mcp_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    audit_logger = logging.getLogger("kubesentinel.mcp.audit")
    audit_logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="kubesentinel.mcp.audit"):
            resp = mcp_client.post(
                "/mcp",
                headers={
                    "X-Agent-Identity": "triage-agent",
                    "X-Caller-User": "sre-viewer",
                    "X-Request-ID": "req-deny-1",
                    "X-Approval-Token": "local-dev-approval-secret-change-in-prod",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "restart_pod",
                        "arguments": {"namespace": "demo-workloads", "pod_name": "checkout-api"},
                    },
                },
            )
    finally:
        audit_logger.propagate = False

    assert resp.status_code == 403
    record = json.loads(caplog.records[0].message)
    assert record["agent_id"] == "triage-agent"
    assert record["decision"] == "deny"


def test_remediation_agent_blocked_in_protected_namespace(mcp_client: TestClient) -> None:
    resp = mcp_client.post(
        "/mcp",
        headers={
            "X-Agent-Identity": "remediation-agent",
            "X-Approval-Token": "local-dev-approval-secret-change-in-prod",
        },
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "restart_pod",
                "arguments": {"namespace": "kube-system", "pod_name": "coredns"},
            },
        },
    )
    assert resp.status_code == 403


def test_remediation_agent_requires_approval_token(mcp_client: TestClient) -> None:
    resp = mcp_client.post(
        "/mcp",
        headers={"X-Agent-Identity": "remediation-agent"},
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "restart_pod",
                "arguments": {"namespace": "demo-workloads", "pod_name": "checkout-api"},
            },
        },
    )
    assert resp.status_code == 403


def test_remediation_agent_restarts_pod_with_impersonation(mcp_client: TestClient) -> None:
    resp = mcp_client.post(
        "/mcp",
        headers={
            "X-Agent-Identity": "remediation-agent",
            "X-Caller-User": "sre-operator",
            "X-Request-ID": "req-ok-1",
            "X-Approval-Token": "local-dev-approval-secret-change-in-prod",
        },
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "restart_pod",
                "arguments": {"namespace": "demo-workloads", "pod_name": "checkout-api"},
            },
        },
    )
    assert resp.status_code == 200
    content = resp.json()["result"]["structuredContent"]
    assert content["restarted"] is True
    assert content["impersonated_as"] == "system:serviceaccount:kubesentinel-app:sa-remediation-agent"
