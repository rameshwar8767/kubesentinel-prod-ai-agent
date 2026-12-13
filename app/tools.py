"""Scoped diagnostic and knowledge tools invoked by the OpsDoc Copilot agent."""

import platform
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import AppSettings
from app.rag import LocalKnowledgeBase

_PROCESS_START = time.monotonic()


def search_knowledge_base(kb: LocalKnowledgeBase, query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """Search local Markdown engineering documentation."""
    hits = kb.search(query=query, top_k=top_k)
    return [
        {
            "source": hit.source,
            "chunk_index": hit.chunk_index,
            "score": hit.score,
            "content": hit.content,
        }
        for hit in hits
    ]


def check_url_health(url: str, settings: AppSettings) -> dict[str, Any]:
    """Safely check an HTTP/HTTPS endpoint status code and latency."""
    if not settings.enable_url_health_tool:
        return {"checked": False, "reason": "URL health tool disabled by configuration."}

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return {"checked": False, "url": url, "reason": "Only valid http/https URLs are allowed."}

    started = time.perf_counter()
    try:
        with httpx.Client(timeout=settings.url_check_timeout_seconds) as client:
            resp = client.get(url)
        return {
            "checked": True,
            "url": url,
            "status_code": resp.status_code,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except httpx.HTTPError as exc:
        return {
            "checked": True,
            "url": url,
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }


def get_runtime_info(kb: LocalKnowledgeBase, settings: AppSettings) -> dict[str, Any]:
    """Return non-sensitive runtime diagnostics for operations troubleshooting."""
    return {
        "app_name": settings.app_name,
        "environment": settings.app_env,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.jarvislabs_model if settings.llm_provider == "jarvislabs" else "mock-opsdoc-v1",
        "uptime_seconds": round(time.monotonic() - _PROCESS_START, 2),
        "python_version": platform.python_version(),
        "docs_loaded": kb.doc_count,
        "chunks_indexed": len(kb.chunks),
    }
