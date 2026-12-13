"""Lightweight local Markdown RAG engine for OpsDoc Copilot."""

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_EMBED_DIM = 256


@dataclass(frozen=True)
class DocChunk:
    """Indexed chunk of a Markdown document."""

    source: str
    chunk_index: int
    content: str
    vector: list[float]


@dataclass(frozen=True)
class SearchHit:
    """Ranked search match returned from the knowledge base."""

    source: str
    chunk_index: int
    score: float
    content: str


def _embed_text(text: str) -> list[float]:
    vec = [0.0] * _EMBED_DIM
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % _EMBED_DIM
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class LocalKnowledgeBase:
    """In-memory Markdown document index loaded from DOCS_DIR at startup."""

    def __init__(self, docs_dir: Path, chunk_size: int = 450, overlap: int = 80) -> None:
        self.docs_dir = docs_dir
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.chunks: list[DocChunk] = []
        self.doc_count = 0

    def load(self) -> int:
        """Scan docs_dir for *.md files, chunk them, and build vectors."""
        self.chunks.clear()
        self.doc_count = 0
        if not self.docs_dir.exists() or not self.docs_dir.is_dir():
            return 0

        step = max(1, self.chunk_size - self.overlap)
        for path in sorted(self.docs_dir.glob("*.md")):
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                continue
            self.doc_count += 1
            start = 0
            idx = 0
            while start < len(text):
                piece = text[start : start + self.chunk_size].strip()
                if piece:
                    self.chunks.append(
                        DocChunk(
                            source=path.name,
                            chunk_index=idx,
                            content=piece,
                            vector=_embed_text(piece),
                        )
                    )
                    idx += 1
                start += step
        return len(self.chunks)

    def search(self, query: str, top_k: int = 3, min_score: float = 0.08) -> list[SearchHit]:
        """Return the top_k most relevant chunks for query."""
        if not self.chunks or not query.strip():
            return []
        q_vec = _embed_text(query)
        hits: list[SearchHit] = []
        for chunk in self.chunks:
            score = _cosine(q_vec, chunk.vector)
            if score >= min_score:
                hits.append(
                    SearchHit(
                        source=chunk.source,
                        chunk_index=chunk.chunk_index,
                        score=round(score, 4),
                        content=chunk.content,
                    )
                )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
