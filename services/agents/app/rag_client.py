"""HTTP client for querying the KubeSentinel RAG service with graceful degradation."""

from typing import Any

import httpx


class RAGClient:
    """Queries runbook retrieval service and degrades gracefully on outage."""

    def __init__(self, *, rag_url: str, http_client: httpx.Client | None = None) -> None:
        self.rag_url = rag_url
        self._http_client = http_client

    def retrieve(
        self,
        *,
        query: str,
        caller_role: str,
        agent_id: str,
        top_k: int = 3,
    ) -> dict[str, Any]:
        """Return retrieved runbook hits or degraded fallback telemetry on error."""
        payload = {
            "query": query,
            "caller_role": caller_role,
            "agent_id": agent_id,
            "top_k": top_k,
        }
        try:
            if self._http_client is not None:
                resp = self._http_client.post(self.rag_url, json=payload)
            else:
                with httpx.Client(timeout=10.0) as client:
                    resp = client.post(self.rag_url, json=payload)
            resp.raise_for_status()
            data = dict(resp.json())
            data["rag_degraded"] = False
            return data
        except httpx.HTTPError as exc:
            return {
                "hits": [],
                "hit_count": 0,
                "top_similarity": 0.0,
                "retrieval_latency_ms": 0.0,
                "rag_degraded": True,
                "error": str(exc),
            }
