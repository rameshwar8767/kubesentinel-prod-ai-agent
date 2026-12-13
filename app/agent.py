"""LangGraph workflow orchestrating RAG retrieval, diagnostic tools, and LLM synthesis."""

import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.config import AppSettings
from app.llm import LLMProvider
from app.rag import LocalKnowledgeBase
from app.tools import check_url_health, get_runtime_info, search_knowledge_base

_URL_RE = re.compile(r"https?://[^\s)\"'>]+", re.IGNORECASE)


class AgentState(TypedDict, total=False):
    """Typed state flowing through the OpsDoc Copilot LangGraph nodes."""

    question: str
    include_sources: bool
    doc_hits: list[dict[str, Any]]
    tool_outputs: dict[str, Any]
    tools_used: list[str]
    answer: str
    usage: dict[str, Any]


def build_agent_graph(
    *,
    kb: LocalKnowledgeBase,
    llm: LLMProvider,
    settings: AppSettings,
) -> Any:
    """Compile the LangGraph StateGraph for OpsDoc Copilot."""

    def retrieve_context(state: AgentState) -> AgentState:
        hits = search_knowledge_base(kb, state["question"], top_k=3)
        return {
            "doc_hits": hits,
            "tools_used": ["search_knowledge_base"],
            "tool_outputs": {"doc_hit_count": len(hits)},
        }

    def run_diagnostic_tools(state: AgentState) -> AgentState:
        tools_used = list(state.get("tools_used", []))
        outputs = dict(state.get("tool_outputs", {}))
        lower_q = state["question"].lower()

        if any(word in lower_q for word in ("uptime", "runtime", "status", "version", "docs", "health")):
            outputs["runtime_info"] = get_runtime_info(kb, settings)
            tools_used.append("get_runtime_info")

        url_match = _URL_RE.search(state["question"])
        if url_match:
            outputs["url_health"] = check_url_health(url_match.group(0), settings)
            tools_used.append("check_url_health")

        return {"tools_used": tools_used, "tool_outputs": outputs}

    def synthesize_answer(state: AgentState) -> AgentState:
        system_prompt = (
            "You are OpsDoc Copilot, an engineering & operations assistant. "
            "Answer accurately using the retrieved internal docs and diagnostic tool outputs. "
            "If the docs do not cover a detail, clearly state what is missing."
        )
        user_prompt = (
            f"Question: {state['question']}\n\n"
            f"Retrieved Documentation:\n{state.get('doc_hits', [])}\n\n"
            f"Tool Diagnostics:\n{state.get('tool_outputs', {})}"
        )
        llm_res = llm.generate(system_prompt=system_prompt, user_prompt=user_prompt)
        return {
            "answer": llm_res.answer,
            "usage": {
                "provider": llm_res.provider,
                "model": llm_res.model,
                "prompt_tokens": llm_res.prompt_tokens,
                "completion_tokens": llm_res.completion_tokens,
                "latency_ms": llm_res.latency_ms,
                "estimated_cost_inr": llm_res.estimated_cost_inr,
            },
        }

    graph = StateGraph(AgentState)
    graph.add_node("retrieve_context", retrieve_context)
    graph.add_node("run_diagnostic_tools", run_diagnostic_tools)
    graph.add_node("synthesize_answer", synthesize_answer)

    graph.add_edge(START, "retrieve_context")
    graph.add_edge("retrieve_context", "run_diagnostic_tools")
    graph.add_edge("run_diagnostic_tools", "synthesize_answer")
    graph.add_edge("synthesize_answer", END)
    return graph.compile()
