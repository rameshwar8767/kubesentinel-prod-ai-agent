"""LangGraph workflow for the scoped KubeSentinel remediation-agent."""

from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from services.agents.app.llm import LLMClient
from services.agents.app.mcp_client import MCPClient


class RemediationState(TypedDict, total=False):
    """State passed between LangGraph remediation nodes."""

    request_id: str
    caller_user: str
    namespace: str
    pod_name: str
    user_prompt: str
    approval_token: str | None
    pre_status: dict[str, Any]
    remediation_result: dict[str, Any]
    tool_calls: list[str]
    summary: str
    aborted: bool
    abort_reason: str
    llm_telemetry: dict[str, Any]


def build_remediation_graph(mcp_client: MCPClient, llm_client: LLMClient) -> Any:
    """Compile the approval-gated remediation StateGraph for remediation-agent."""

    def inspect_target_pod(state: RemediationState) -> RemediationState:
        pre_status = mcp_client.call_tool(
            tool_name="get_pod_status",
            arguments={"namespace": state["namespace"], "pod_name": state["pod_name"]},
            caller_user=state["caller_user"],
            request_id=state["request_id"],
        )
        return {"pre_status": pre_status, "tool_calls": ["get_pod_status"], "aborted": False}

    def route_after_inspect(state: RemediationState) -> Literal["execute_restart", "abort_remediation"]:
        if not state.get("approval_token"):
            return "abort_remediation"
        if not state.get("pre_status", {}).get("found", False):
            return "abort_remediation"
        return "execute_restart"

    def abort_remediation(state: RemediationState) -> RemediationState:
        reason = (
            "Missing approval_token for mutating action."
            if not state.get("approval_token")
            else f"Target pod '{state['pod_name']}' not found in namespace '{state['namespace']}'."
        )
        return {"aborted": True, "abort_reason": reason, "summary": f"Remediation aborted: {reason}"}

    def execute_restart(state: RemediationState) -> RemediationState:
        result = mcp_client.call_tool(
            tool_name="restart_pod",
            arguments={"namespace": state["namespace"], "pod_name": state["pod_name"]},
            caller_user=state["caller_user"],
            request_id=state["request_id"],
            approval_token=state.get("approval_token"),
        )
        calls = list(state.get("tool_calls", []))
        calls.append("restart_pod")
        return {"remediation_result": result, "tool_calls": calls}

    def summarize_action(state: RemediationState) -> RemediationState:
        system_prompt = (
            "You are KubeSentinel Remediation Agent. Summarize the executed Kubernetes remediation "
            "concisely, stating the acting Kubernetes identity."
        )
        user_content = (
            f"Operator request: {state['user_prompt']}\n"
            f"Action result: {state['remediation_result']}"
        )
        llm_resp = llm_client.generate(system_prompt=system_prompt, user_prompt=user_content)
        return {
            "summary": llm_resp.content,
            "llm_telemetry": {
                "model": llm_resp.model,
                "provider": llm_resp.provider,
                "prompt_tokens": llm_resp.prompt_tokens,
                "completion_tokens": llm_resp.completion_tokens,
                "latency_ms": llm_resp.latency_ms,
                "estimated_cost_usd": llm_resp.estimated_cost_usd,
            },
        }

    graph = StateGraph(RemediationState)
    graph.add_node("inspect_target_pod", inspect_target_pod)
    graph.add_node("abort_remediation", abort_remediation)
    graph.add_node("execute_restart", execute_restart)
    graph.add_node("summarize_action", summarize_action)

    graph.add_edge(START, "inspect_target_pod")
    graph.add_conditional_edges("inspect_target_pod", route_after_inspect)
    graph.add_edge("abort_remediation", END)
    graph.add_edge("execute_restart", "summarize_action")
    graph.add_edge("summarize_action", END)
    return graph.compile()
