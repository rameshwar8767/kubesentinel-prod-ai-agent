"""KubeSentinel MCP JSON-RPC Server with per-agent tool authorization and audit logging."""

from datetime import UTC, datetime
import json
import logging
import time
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from services.mcp_server.app.config import MCPSettings, get_mcp_settings
from services.mcp_server.app.k8s_client import K8sBackend, LiveK8sBackend, SimulatedK8sBackend
from services.mcp_server.app.policy import AGENT_TOOL_ALLOWLIST, evaluate_tool_policy

_audit_logger = logging.getLogger("kubesentinel.mcp.audit")
if not _audit_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _audit_logger.addHandler(_handler)
_audit_logger.setLevel(logging.INFO)
_audit_logger.propagate = False

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_pod_status",
        "description": "Read pod phase, termination reason, and restart count in an allowed namespace.",
        "inputSchema": {
            "type": "object",
            "properties": {"namespace": {"type": "string"}, "pod_name": {"type": "string"}},
            "required": ["namespace", "pod_name"],
        },
    },
    {
        "name": "get_pod_logs",
        "description": "Fetch recent log lines from a pod in an allowed namespace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string"},
                "pod_name": {"type": "string"},
                "tail_lines": {"type": "integer", "default": 50},
            },
            "required": ["namespace", "pod_name"],
        },
    },
    {
        "name": "list_namespace_events",
        "description": "List recent Kubernetes warning and normal events in an allowed namespace.",
        "inputSchema": {
            "type": "object",
            "properties": {"namespace": {"type": "string"}},
            "required": ["namespace"],
        },
    },
    {
        "name": "restart_pod",
        "description": "Delete a failing pod so its controller recreates it (requires remediation-agent + approval).",
        "inputSchema": {
            "type": "object",
            "properties": {"namespace": {"type": "string"}, "pod_name": {"type": "string"}},
            "required": ["namespace", "pod_name"],
        },
    },
]

app = FastAPI(title="KubeSentinel MCP Server", version="0.1.0")

_backend: K8sBackend | None = None


def get_k8s_backend(settings: Annotated[MCPSettings, Depends(get_mcp_settings)]) -> K8sBackend:
    """Return configured Kubernetes backend (simulated locally, live cluster in Kind/EKS)."""
    global _backend
    if _backend is None:
        _backend = LiveK8sBackend() if settings.k8s_backend == "kubernetes" else SimulatedK8sBackend()
    return _backend


class MCPJsonRpcRequest(BaseModel):
    """MCP JSON-RPC 2.0 request envelope."""

    jsonrpc: str = "2.0"
    id: str | int = 1
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


def _emit_mcp_audit(
    *,
    request_id: str,
    agent_id: str,
    caller_user: str,
    tool_name: str,
    namespace: str,
    decision: str,
    reason: str,
    impersonate_user: str | None,
    duration_ms: float,
) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event_type": "mcp_tool_execution",
        "request_id": request_id,
        "agent_id": agent_id,
        "caller_user": caller_user,
        "impersonate_user": impersonate_user,
        "tool_name": tool_name,
        "namespace": namespace,
        "decision": decision,
        "reason": reason,
        "duration_ms": round(duration_ms, 2),
    }
    _audit_logger.info(json.dumps(record, separators=(",", ":")))


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@app.post("/mcp")
def handle_mcp(
    rpc: MCPJsonRpcRequest,
    settings: Annotated[MCPSettings, Depends(get_mcp_settings)],
    backend: Annotated[K8sBackend, Depends(get_k8s_backend)],
    x_agent_identity: Annotated[str, Header()] = "",
    x_caller_user: Annotated[str, Header()] = "unknown",
    x_request_id: Annotated[str, Header()] = "no-request-id",
    x_approval_token: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Handle MCP JSON-RPC initialize, tools/list, and policy-gated tools/call."""
    if rpc.method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rpc.id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "kubesentinel-k8s-mcp", "version": "0.1.0"},
                "capabilities": {"tools": {}},
            },
        }

    if rpc.method == "tools/list":
        allowed = AGENT_TOOL_ALLOWLIST.get(x_agent_identity, frozenset())
        visible_tools = [tool for tool in TOOL_DEFINITIONS if tool["name"] in allowed]
        return {"jsonrpc": "2.0", "id": rpc.id, "result": {"tools": visible_tools}}

    if rpc.method != "tools/call":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported MCP method '{rpc.method}'.")

    tool_name = str(rpc.params.get("name", ""))
    arguments = rpc.params.get("arguments", {}) or {}
    namespace = str(arguments.get("namespace", ""))
    allowed_namespaces = {ns.strip() for ns in settings.k8s_namespace_allowlist.split(",") if ns.strip()}

    started = time.perf_counter()
    policy = evaluate_tool_policy(
        agent_id=x_agent_identity,
        tool_name=tool_name,
        namespace=namespace,
        allowed_namespaces=allowed_namespaces,
        approval_token=x_approval_token,
        expected_approval_token=settings.approval_secret,
    )

    if not policy.allowed or policy.impersonate_user is None:
        _emit_mcp_audit(
            request_id=x_request_id,
            agent_id=x_agent_identity,
            caller_user=x_caller_user,
            tool_name=tool_name,
            namespace=namespace,
            decision="deny",
            reason=policy.reason,
            impersonate_user=None,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=policy.reason)

    result = _dispatch_tool(backend, tool_name, arguments, policy.impersonate_user)
    _emit_mcp_audit(
        request_id=x_request_id,
        agent_id=x_agent_identity,
        caller_user=x_caller_user,
        tool_name=tool_name,
        namespace=namespace,
        decision="allow",
        reason="executed",
        impersonate_user=policy.impersonate_user,
        duration_ms=(time.perf_counter() - started) * 1000,
    )
    return {
        "jsonrpc": "2.0",
        "id": rpc.id,
        "result": {"content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": result},
    }


def _dispatch_tool(
    backend: K8sBackend, tool_name: str, arguments: dict[str, Any], impersonate_user: str
) -> dict[str, Any]:
    namespace = str(arguments["namespace"])
    if tool_name == "get_pod_status":
        return backend.get_pod_status(
            namespace=namespace,
            pod_name=str(arguments["pod_name"]),
            impersonate_user=impersonate_user,
        )
    if tool_name == "get_pod_logs":
        return backend.get_pod_logs(
            namespace=namespace,
            pod_name=str(arguments["pod_name"]),
            tail_lines=int(arguments.get("tail_lines", 50)),
            impersonate_user=impersonate_user,
        )
    if tool_name == "list_namespace_events":
        return backend.list_namespace_events(namespace=namespace, impersonate_user=impersonate_user)
    if tool_name == "restart_pod":
        return backend.restart_pod(
            namespace=namespace,
            pod_name=str(arguments["pod_name"]),
            impersonate_user=impersonate_user,
        )
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown tool '{tool_name}'.")
