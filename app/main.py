"""OpsDoc Copilot FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from pathlib import Path
import time
from typing import Annotated, Any
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent import build_agent_graph
from app.config import AppSettings, get_settings
from app.llm import LLMInferenceError, LLMProvider, build_llm_provider
from app.logging_setup import get_json_logger, log_event
from app.rag import LocalKnowledgeBase

_kb: LocalKnowledgeBase | None = None
_metrics = {
    "requests_total": 0,
    "requests_failed": 0,
    "total_prompt_tokens": 0,
    "total_completion_tokens": 0,
    "total_estimated_cost_inr": 0.0,
}


def get_knowledge_base(settings: Annotated[AppSettings, Depends(get_settings)]) -> LocalKnowledgeBase:
    """Return initialized knowledge base."""
    global _kb
    if _kb is None:
        _kb = LocalKnowledgeBase(Path(settings.docs_dir))
        _kb.load()
    return _kb


def get_llm(settings: Annotated[AppSettings, Depends(get_settings)]) -> LLMProvider:
    """Provide configured LLM provider (Jarvislabs or mock)."""
    try:
        return build_llm_provider(settings)
    except LLMInferenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize knowledge base on startup and emit lifecycle JSON log."""
    settings = get_settings()
    logger = get_json_logger(level=settings.log_level)
    kb = get_knowledge_base(settings)
    log_event(
        logger,
        "app_startup",
        app_name=settings.app_name,
        env=settings.app_env,
        llm_provider=settings.llm_provider,
        docs_loaded=kb.doc_count,
        chunks_indexed=len(kb.chunks),
    )
    yield


app = FastAPI(
    title="OpsDoc Copilot",
    description="Standalone AI Engineering & Operations Assistant (FastAPI + LangGraph + Jarvislabs).",
    version="1.0.0",
    lifespan=lifespan,
)


class AskRequest(BaseModel):
    """User question payload."""

    question: str = Field(min_length=2, max_length=2000)
    include_sources: bool = True


class SourceCitation(BaseModel):
    """Document snippet cited in the response."""

    source: str
    score: float
    excerpt: str


class AskResponse(BaseModel):
    """Structured response including citations, tools used, and LLM usage."""

    request_id: str
    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)


@app.get("/healthz", tags=["probes"])
def healthz() -> dict[str, str]:
    """Liveness probe: confirms the HTTP server event loop is responsive."""
    return {"status": "ok"}


@app.get("/readyz", tags=["probes"])
def readyz(
    settings: Annotated[AppSettings, Depends(get_settings)],
    kb: Annotated[LocalKnowledgeBase, Depends(get_knowledge_base)],
):
    """Readiness probe: confirms docs are indexed and LLM configuration is valid."""
    if kb.doc_count == 0:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "reason": f"No Markdown docs found in '{settings.docs_dir}'."},
        )
    if settings.llm_provider == "jarvislabs" and not settings.jarvislabs_base_url.strip():
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "reason": "JARVISLABS_BASE_URL is required when LLM_PROVIDER=jarvislabs."},
        )
    return {
        "status": "ready",
        "environment": settings.app_env,
        "llm_provider": settings.llm_provider,
        "docs_loaded": kb.doc_count,
    }


@app.get("/api/v1/stats", tags=["observability"])
def runtime_stats() -> dict[str, Any]:
    """Lightweight in-process request, token, and cost counters."""
    return dict(_metrics)


@app.post("/api/v1/ask", response_model=AskResponse, tags=["agent"])
def ask_agent(
    request: Request,
    body: AskRequest,
    settings: Annotated[AppSettings, Depends(get_settings)],
    kb: Annotated[LocalKnowledgeBase, Depends(get_knowledge_base)],
    llm: Annotated[LLMProvider, Depends(get_llm)],
) -> AskResponse:
    """Run the OpsDoc Copilot LangGraph workflow and return a grounded answer."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    logger = get_json_logger(level=settings.log_level)
    started = time.perf_counter()
    _metrics["requests_total"] += 1

    graph = build_agent_graph(kb=kb, llm=llm, settings=settings)
    try:
        result = graph.invoke({"question": body.question, "include_sources": body.include_sources})
    except LLMInferenceError as exc:
        _metrics["requests_failed"] += 1
        log_event(
            logger,
            "agent_request_failed",
            request_id=request_id,
            error=str(exc),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    usage = result.get("usage", {})
    _metrics["total_prompt_tokens"] += int(usage.get("prompt_tokens", 0))
    _metrics["total_completion_tokens"] += int(usage.get("completion_tokens", 0))
    _metrics["total_estimated_cost_inr"] = round(
        _metrics["total_estimated_cost_inr"] + float(usage.get("estimated_cost_inr", 0.0)), 6
    )

    total_ms = round((time.perf_counter() - started) * 1000, 2)
    log_event(
        logger,
        "agent_request_completed",
        request_id=request_id,
        tools_used=result.get("tools_used", []),
        provider=usage.get("provider"),
        model=usage.get("model"),
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        estimated_cost_inr=usage.get("estimated_cost_inr", 0.0),
        total_latency_ms=total_ms,
    )

    citations: list[SourceCitation] = []
    if body.include_sources:
        for hit in result.get("doc_hits", []):
            citations.append(
                SourceCitation(
                    source=hit["source"],
                    score=hit["score"],
                    excerpt=hit["content"][:200],
                )
            )

    return AskResponse(
        request_id=request_id,
        answer=result["answer"],
        sources=citations,
        tools_used=result.get("tools_used", []),
        usage=usage,
    )
