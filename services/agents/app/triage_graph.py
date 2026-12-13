"""LangGraph workflow for the read-only KubeSentinel triage-agent."""

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from services.agents.app.llm import LLMClient
from services.agents.app.mcp_client import MCPClient


class TriageState(TypedDict, total=False):
    """State passed between LangGraph triage nodes."""

    request_id: str
    caller_user: str
    namespace: str
    pod_name: str
    user_prompt: str
    evidence: dict[str, Any]
    tool_calls: list[str]
    diagnosis: str
    llm_telemetry: dict[str, Any]


def build_triage_graph(mcp_client: MCPClient, llm_client: LLMClient) -> Any:
    """Compile the read-only diagnostic StateGraph for triage-agent."""

    def collect_cluster_evidence(state: TriageState) -> TriageState:
        ns = state["namespace"]
        pod = state["pod_name"]
        caller = state["caller_user"]
        req_id = state["request_id"]

        status_data = mcp_client.call_tool(
            tool_name="get_pod_status",
            arguments={"namespace": ns, "pod_name": pod},
            caller_user=caller,
            request_id=req_id,
        )
        logs_data = mcp_client.call_tool(
            tool_name="get_pod_logs",
            arguments={"namespace": ns, "pod_name": pod, "tail_lines": 50},
            caller_user=caller,
            request_id=req_id,
        )
        events_data = mcp_client.call_tool(
            tool_name="list_namespace_events",
            arguments={"namespace": ns},
            caller_user=caller,
            request_id=req_id,
        )
        return {
            "evidence": {"status": status_data, "logs": logs_data, "events": events_data},
            "tool_calls": ["get_pod_status", "get_pod_logs", "list_namespace_events"],
        }

    def diagnose_incident(state: TriageState) -> TriageState:
        system_prompt = (
            "You are KubeSentinel Triage Agent (read-only). Analyze Kubernetes pod status, logs, "
            "and events strictly from the provided evidence. Never fabricate pod metrics."
        )
        user_content = (
            f"Operator question: {state['user_prompt']}\n"
            f"Target: {state['namespace']}/{state['pod_name']}\n"
            f"Cluster evidence: {state['evidence']}"
        )
        llm_resp = llm_client.generate(system_prompt=system_prompt, user_prompt=user_content)
        return {
            "diagnosis": llm_resp.content,
            "llm_telemetry": {
                "model": llm_resp.model,
                "provider": llm_resp.provider,
                "prompt_tokens": llm_resp.prompt_tokens,
                "completion_tokens": llm_resp.completion_tokens,
                "latency_ms": llm_resp.latency_ms,
                "estimated_cost_usd": llm_resp.estimated_cost_usd,
            },
        }

    graph = StateGraph(TriageState)
    graph.add_node("collect_cluster_evidence", collect_cluster_evidence)
    graph.add_node("diagnose_incident", diagnose_incident)
    graph.add_edge(START, "collect_cluster_evidence")
    graph.add_edge("collect_cluster_evidence", "diagnose_incident")
    graph.add_edge("diagnose_incident", END)
    return graph.compile()
