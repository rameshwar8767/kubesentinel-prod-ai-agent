"""KubeSentinel AI Agents FastAPI service hosting triage and remediation graphs."""

from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, status
import httpx
from pydantic import BaseModel, Field

from services.agents.app.config import AgentSettings, get_agent_settings
from services.agents.app.llm import LLMClient, build_llm_client
from services.agents.app.mcp_client import MCPClient, MCPToolError
from services.agents.app.rag_client import RAGClient
from services.agents.app.remediation_graph import build_remediation_graph
from services.agents.app.triage_graph import build_triage_graph

app = FastAPI(title="KubeSentinel Agents Service", version="0.1.0")

# Optional test overrides for injecting ASGI/Mock httpx.Client instances.
_http_client_override: httpx.Client | None = None
_rag_http_client_override: httpx.Client | None = None


def get_llm_client(settings: Annotated[AgentSettings, Depends(get_agent_settings)]) -> LLMClient:
    """Provide configured LLM adapter."""
    return build_llm_client(settings)


class AgentExecutionRequest(BaseModel):
    """Payload forwarded by the API Gateway to an agent runner."""

    request_id: str
    caller_user: str
    caller_role: str = "viewer"
    namespace: str = Field(default="demo-workloads", min_length=1, max_length=63)
    pod_name: str = Field(default="checkout-api", min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=2000)
    approval_token: str | None = None


class AgentExecutionResponse(BaseModel):
    """Structured result returned by an agent run."""

    agent_identity: str
    namespace: str
    pod_name: str
    summary: str
    tool_calls: list[str]
    evidence: dict[str, Any] = Field(default_factory=dict)
    llm_telemetry: dict[str, Any] = Field(default_factory=dict)
    rag_telemetry: dict[str, Any] = Field(default_factory=dict)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@app.post("/api/v1/agents/triage", response_model=AgentExecutionResponse)
def run_triage(
    body: AgentExecutionRequest,
    settings: Annotated[AgentSettings, Depends(get_agent_settings)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
) -> AgentExecutionResponse:
    """Execute the read-only LangGraph triage workflow under triage-agent identity."""
    if settings.agent_identity not in {"all", "triage-agent"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Pod identity '{settings.agent_identity}' cannot execute triage-agent.",
        )

    mcp = MCPClient(
        mcp_url=settings.mcp_server_url,
        agent_id="triage-agent",
        http_client=_http_client_override,
    )
    rag = (
        RAGClient(rag_url=settings.rag_service_url, http_client=_rag_http_client_override)
        if settings.rag_enabled
        else None
    )
    graph = build_triage_graph(mcp, llm_client, rag)
    try:
        result = graph.invoke(
            {
                "request_id": body.request_id,
                "caller_user": body.caller_user,
                "caller_role": body.caller_role,
                "namespace": body.namespace,
                "pod_name": body.pod_name,
                "user_prompt": body.prompt,
            }
        )
    except MCPToolError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return AgentExecutionResponse(
        agent_identity="triage-agent",
        namespace=body.namespace,
        pod_name=body.pod_name,
        summary=result["diagnosis"],
        tool_calls=result.get("tool_calls", []),
        evidence=result.get("evidence", {}),
        llm_telemetry=result.get("llm_telemetry", {}),
        rag_telemetry=result.get("rag_telemetry", {}),
    )


@app.post("/api/v1/agents/remediate", response_model=AgentExecutionResponse)
def run_remediation(
    body: AgentExecutionRequest,
    settings: Annotated[AgentSettings, Depends(get_agent_settings)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
) -> AgentExecutionResponse:
    """Execute the approval-gated LangGraph remediation workflow under remediation-agent identity."""
    if settings.agent_identity not in {"all", "remediation-agent"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Pod identity '{settings.agent_identity}' cannot execute remediation-agent.",
        )

    mcp = MCPClient(
        mcp_url=settings.mcp_server_url,
        agent_id="remediation-agent",
        http_client=_http_client_override,
    )
    graph = build_remediation_graph(mcp, llm_client)
    try:
        result = graph.invoke(
            {
                "request_id": body.request_id,
                "caller_user": body.caller_user,
                "namespace": body.namespace,
                "pod_name": body.pod_name,
                "user_prompt": body.prompt,
                "approval_token": body.approval_token,
            }
        )
    except MCPToolError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    if result.get("aborted"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["abort_reason"])

    return AgentExecutionResponse(
        agent_identity="remediation-agent",
        namespace=body.namespace,
        pod_name=body.pod_name,
        summary=result["summary"],
        tool_calls=result.get("tool_calls", []),
        evidence=result.get("remediation_result", {}),
        llm_telemetry=result.get("llm_telemetry", {}),
    )
