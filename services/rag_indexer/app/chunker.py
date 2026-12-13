"""Markdown runbook parser with frontmatter metadata and overlapping chunking."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunbookChunk:
    """Single searchable runbook chunk carrying access-control metadata."""

    doc_id: str
    title: str
    access_scope: str
    chunk_index: int
    content: str
    source_path: str


def _parse_frontmatter(raw_text: str, fallback_id: str) -> tuple[dict[str, str], str]:
    lines = raw_text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {"doc_id": fallback_id, "title": fallback_id, "access_scope": "all-agents"}, raw_text

    metadata: dict[str, str] = {}
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
        if ":" in lines[idx]:
            key, value = lines[idx].split(":", 1)
            metadata[key.strip()] = value.strip()

    if end_idx is None:
        return {"doc_id": fallback_id, "title": fallback_id, "access_scope": "all-agents"}, raw_text

    body = "\n".join(lines[end_idx + 1 :]).strip()
    metadata.setdefault("doc_id", fallback_id)
    metadata.setdefault("title", fallback_id)
    metadata.setdefault("access_scope", "all-agents")
    return metadata, body


def chunk_runbook_file(path: Path, *, chunk_size: int = 500, overlap: int = 80) -> list[RunbookChunk]:
    """Parse a Markdown runbook and split it into overlapping text chunks."""
    raw_text = path.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw_text, fallback_id=path.stem)
    header_prefix = f"{meta['title']} | {meta.get('failure_signature', '')}\n".strip()
    full_text = f"{header_prefix}\n{body}".strip()

    chunks: list[RunbookChunk] = []
    start = 0
    idx = 0
    step = max(1, chunk_size - overlap)
    while start < len(full_text):
        piece = full_text[start : start + chunk_size].strip()
        if piece:
            chunks.append(
                RunbookChunk(
                    doc_id=meta["doc_id"],
                    title=meta["title"],
                    access_scope=meta["access_scope"],
                    chunk_index=idx,
                    content=piece,
                    source_path=path.name,
                )
            )
            idx += 1
        start += step

    return chunks


def load_runbooks_from_dir(directory: Path) -> list[RunbookChunk]:
    """Load and chunk all Markdown runbooks from a directory."""
    if not directory.exists():
        return []
    chunks: list[RunbookChunk] = []
    for file_path in sorted(directory.glob("*.md")):
        chunks.extend(chunk_runbook_file(file_path))
    return chunks
