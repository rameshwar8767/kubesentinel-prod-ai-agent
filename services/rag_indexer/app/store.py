"""Vector storage backends (in-memory and PostgreSQL pgvector) with access-scope filtering."""

from dataclasses import dataclass
import math
from typing import Protocol

from services.rag_indexer.app.chunker import RunbookChunk


@dataclass(frozen=True)
class RetrievedChunk:
    """Search hit returned by the vector store."""

    doc_id: str
    title: str
    access_scope: str
    chunk_index: int
    content: str
    similarity: float


class VectorStore(Protocol):
    """Interface for storing and querying runbook embeddings with scope filtering."""

    def upsert_chunks(self, items: list[tuple[RunbookChunk, list[float]]]) -> int: ...

    def search(
        self,
        *,
        query_vector: list[float],
        allowed_scopes: list[str],
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]: ...


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class InMemoryVectorStore:
    """Zero-dependency vector store enforcing access_scope filtering in memory."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, int], tuple[RunbookChunk, list[float]]] = {}

    def upsert_chunks(self, items: list[tuple[RunbookChunk, list[float]]]) -> int:
        for chunk, vector in items:
            self._records[(chunk.doc_id, chunk.chunk_index)] = (chunk, vector)
        return len(items)

    def search(
        self,
        *,
        query_vector: list[float],
        allowed_scopes: list[str],
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]:
        scope_set = set(allowed_scopes)
        scored: list[RetrievedChunk] = []
        for chunk, vec in self._records.values():
            if chunk.access_scope not in scope_set:
                continue
            sim = _cosine_similarity(query_vector, vec)
            if sim >= min_similarity:
                scored.append(
                    RetrievedChunk(
                        doc_id=chunk.doc_id,
                        title=chunk.title,
                        access_scope=chunk.access_scope,
                        chunk_index=chunk.chunk_index,
                        content=chunk.content,
                        similarity=round(sim, 4),
                    )
                )
        scored.sort(key=lambda item: item.similarity, reverse=True)
        return scored[:top_k]


class PgVectorStore:
    """PostgreSQL + pgvector store enforcing access_scope filtering at SQL query time."""

    def __init__(self, dsn: str, dimensions: int = 384) -> None:
        self.dsn = dsn
        self.dimensions = dimensions
        self._initialized = False

    def _connect(self):
        from pgvector.psycopg import register_vector
        import psycopg

        conn = psycopg.connect(self.dsn)
        register_vector(conn)
        if not self._initialized:
            self._ensure_schema(conn)
            self._initialized = True
        return conn

    def _ensure_schema(self, conn) -> None:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS runbook_chunks (
                    id BIGSERIAL PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    access_scope TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    embedding VECTOR({self.dimensions}) NOT NULL,
                    UNIQUE (doc_id, chunk_index)
                );
                """
            )
            conn.commit()

    def upsert_chunks(self, items: list[tuple[RunbookChunk, list[float]]]) -> int:
        if not items:
            return 0
        with self._connect() as conn:
            with conn.cursor() as cur:
                for chunk, vector in items:
                    cur.execute(
                        """
                        INSERT INTO runbook_chunks
                            (doc_id, title, access_scope, chunk_index, content, source_path, embedding)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (doc_id, chunk_index) DO UPDATE SET
                            title = EXCLUDED.title,
                            access_scope = EXCLUDED.access_scope,
                            content = EXCLUDED.content,
                            source_path = EXCLUDED.source_path,
                            embedding = EXCLUDED.embedding;
                        """,
                        (
                            chunk.doc_id,
                            chunk.title,
                            chunk.access_scope,
                            chunk.chunk_index,
                            chunk.content,
                            chunk.source_path,
                            vector,
                        ),
                    )
                conn.commit()
        return len(items)

    def search(
        self,
        *,
        query_vector: list[float],
        allowed_scopes: list[str],
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]:
        if not allowed_scopes:
            return []
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT doc_id, title, access_scope, chunk_index, content,
                           1 - (embedding <=> %s::vector) AS similarity
                    FROM runbook_chunks
                    WHERE access_scope = ANY(%s)
                      AND (1 - (embedding <=> %s::vector)) >= %s
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s;
                    """,
                    (query_vector, allowed_scopes, query_vector, min_similarity, query_vector, top_k),
                )
                rows = cur.fetchall()
        return [
            RetrievedChunk(
                doc_id=row[0],
                title=row[1],
                access_scope=row[2],
                chunk_index=int(row[3]),
                content=row[4],
                similarity=round(float(row[5]), 4),
            )
            for row in rows
        ]
