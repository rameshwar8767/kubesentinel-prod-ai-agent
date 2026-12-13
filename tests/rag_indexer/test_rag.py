"""Tests for KubeSentinel RAG chunking, vector retrieval, and document access controls."""

from pathlib import Path

from fastapi.testclient import TestClient

from services.rag_indexer.app import main as rag_main
from services.rag_indexer.app.config import RAGSettings
from services.rag_indexer.app.service import RAGService


def test_rag_retrieves_oomkilled_runbook_for_viewer() -> None:
    service = RAGService(settings=RAGSettings(rag_backend="memory", runbooks_dir="runbooks"))
    indexed = service.ingest_directory(Path("runbooks"))
    assert indexed >= 4

    result = service.retrieve(
        query="OOMKilled exit code 137 CrashLoopBackOff",
        caller_role="viewer",
        agent_id="triage-agent",
        top_k=2,
    )
    assert result.hit_count >= 1
    assert result.chunks[0].doc_id == "rb-oomkilled-001"
    assert result.top_similarity > 0.2


def test_rag_blocks_restricted_security_doc_from_viewer_and_triage_agent() -> None:
    service = RAGService(settings=RAGSettings(rag_backend="memory", runbooks_dir="runbooks"))
    service.ingest_directory(Path("runbooks"))

    viewer_res = service.retrieve(
        query="jwt_secret break-glass rotation kms",
        caller_role="viewer",
        agent_id="triage-agent",
        top_k=5,
    )
    assert all(chunk.doc_id != "rb-sec-999" for chunk in viewer_res.chunks)

    # Even if an admin invokes triage-agent, triage-agent stays blocked from restricted-security docs.
    triage_res = service.retrieve(
        query="jwt_secret break-glass rotation kms",
        caller_role="admin",
        agent_id="triage-agent",
        top_k=5,
    )
    assert all(chunk.doc_id != "rb-sec-999" for chunk in triage_res.chunks)

    # Admin calling remediation/security scope can access restricted-security docs.
    admin_res = service.retrieve(
        query="jwt_secret break-glass rotation kms",
        caller_role="admin",
        agent_id="remediation-agent",
        top_k=5,
    )
    assert any(chunk.doc_id == "rb-sec-999" for chunk in admin_res.chunks)


def test_rag_fastapi_endpoints() -> None:
    rag_main._rag_service = None
    client = TestClient(rag_main.app)

    ingest_resp = client.post("/api/v1/rag/ingest")
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["indexed_chunks"] >= 4

    retrieve_resp = client.post(
        "/api/v1/rag/retrieve",
        json={
            "query": "ImagePullBackOff ECR unauthorized",
            "caller_role": "viewer",
            "agent_id": "triage-agent",
            "top_k": 2,
        },
    )
    assert retrieve_resp.status_code == 200
    body = retrieve_resp.json()
    assert body["hit_count"] >= 1
    assert body["hits"][0]["doc_id"] == "rb-imagepull-002"
