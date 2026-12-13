"""KubeSentinel RAG Microservice exposing ingestion and scoped retrieval APIs."""

from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from services.rag_indexer.app.config import RAGSettings, get_rag_settings
from services.rag_indexer.app.service import RAGService

app = FastAPI(title="KubeSentinel RAG Service", version="0.1.0")

_rag_service: RAGService | None = None


def get_rag_service(settings: Annotated[RAGSettings, Depends(get_rag_settings)]) -> RAGService:
    """Provide singleton RAG service and auto-index local runbooks on first access."""
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService(settings=settings)
        _rag_service.ingest_directory(Path(settings.runbooks_dir))
    return _rag_service


class RetrieveRequest(BaseModel):
    """Scoped RAG query payload."""

    query: str = Field(min_length=1, max_length=2000)
    caller_role: str = "viewer"
    agent_id: str = "triage-agent"
    top_k: int = Field(default=3, ge=1, le=10)


class RetrieveChunkOut(BaseModel):
    """Serialized retrieved chunk."""

    doc_id: str
    title: str
    access_scope: str
    similarity: float
    content: str


class RetrieveResponse(BaseModel):
    """RAG retrieval response with telemetry."""

    hits: list[RetrieveChunkOut]
    allowed_scopes: list[str]
    hit_count: int
    top_similarity: float
    retrieval_latency_ms: float


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@app.post("/api/v1/rag/ingest")
def ingest_runbooks(service: Annotated[RAGService, Depends(get_rag_service)]) -> dict[str, int]:
    """Re-index runbooks from disk."""
    count = service.ingest_directory()
    return {"indexed_chunks": count}


@app.post("/api/v1/rag/retrieve", response_model=RetrieveResponse)
def retrieve_runbooks(
    body: RetrieveRequest,
    service: Annotated[RAGService, Depends(get_rag_service)],
) -> RetrieveResponse:
    """Retrieve relevant runbooks constrained by caller role and agent identity."""
    result = service.retrieve(
        query=body.query,
        caller_role=body.caller_role,
        agent_id=body.agent_id,
        top_k=body.top_k,
    )
    return RetrieveResponse(
        hits=[
            RetrieveChunkOut(
                doc_id=c.doc_id,
                title=c.title,
                access_scope=c.access_scope,
                similarity=c.similarity,
                content=c.content,
            )
            for c in result.chunks
        ],
        allowed_scopes=result.allowed_scopes,
        hit_count=result.hit_count,
        top_similarity=result.top_similarity,
        retrieval_latency_ms=result.retrieval_latency_ms,
    )
