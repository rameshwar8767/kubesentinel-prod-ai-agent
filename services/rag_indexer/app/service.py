"""RAG service orchestrating ingestion, scope-based access control, and telemetry."""

from dataclasses import dataclass
from pathlib import Path
import time

from services.rag_indexer.app.chunker import load_runbooks_from_dir
from services.rag_indexer.app.config import RAGSettings
from services.rag_indexer.app.embeddings import EmbeddingClient, build_embedding_client
from services.rag_indexer.app.store import InMemoryVectorStore, PgVectorStore, RetrievedChunk, VectorStore

# Maps caller role / agent identity to allowed runbook access_scope values.
ROLE_ACCESS_SCOPES: dict[str, list[str]] = {
    "viewer": ["all-agents"],
    "operator": ["all-agents", "operator-only"],
    "admin": ["all-agents", "operator-only", "restricted-security"],
}


@dataclass(frozen=True)
class RAGRetrievalResult:
    """RAG query output with retrieval quality and latency telemetry."""

    chunks: list[RetrievedChunk]
    allowed_scopes: list[str]
    retrieval_latency_ms: float
    hit_count: int
    top_similarity: float


class RAGService:
    """Coordinates runbook indexing and access-controlled vector retrieval."""

    def __init__(
        self,
        *,
        settings: RAGSettings,
        embedding_client: EmbeddingClient | None = None,
        vector_store: VectorStore | None = None,
    ) -> None:
        self.settings = settings
        self.embedding_client = embedding_client or build_embedding_client(settings)
        if vector_store is not None:
            self.vector_store = vector_store
        elif settings.rag_backend == "pgvector":
            self.vector_store = PgVectorStore(
                dsn=settings.pgvector_dsn,
                dimensions=settings.embedding_dimensions,
            )
        else:
            self.vector_store = InMemoryVectorStore()

    def ingest_directory(self, directory: Path | None = None) -> int:
        """Chunk, embed, and upsert all Markdown runbooks from disk."""
        target = directory or Path(self.settings.runbooks_dir)
        chunks = load_runbooks_from_dir(target)
        embedded = [(chunk, self.embedding_client.embed(chunk.content)) for chunk in chunks]
        return self.vector_store.upsert_chunks(embedded)

    def retrieve(
        self,
        *,
        query: str,
        caller_role: str = "viewer",
        agent_id: str = "triage-agent",
        top_k: int = 3,
    ) -> RAGRetrievalResult:
        """Embed query and return only chunks permitted for caller_role and agent_id."""
        started = time.perf_counter()
        # Defense in depth: triage-agent never receives restricted-security docs regardless of role.
        scopes = list(ROLE_ACCESS_SCOPES.get(caller_role, ["all-agents"]))
        if agent_id == "triage-agent" and "restricted-security" in scopes:
            scopes.remove("restricted-security")

        query_vec = self.embedding_client.embed(query)
        hits = self.vector_store.search(
            query_vector=query_vec,
            allowed_scopes=scopes,
            top_k=top_k,
            min_similarity=self.settings.min_similarity,
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        top_sim = hits[0].similarity if hits else 0.0
        return RAGRetrievalResult(
            chunks=hits,
            allowed_scopes=scopes,
            retrieval_latency_ms=latency_ms,
            hit_count=len(hits),
            top_similarity=top_sim,
        )
