"""FastAPI entrypoint exposing health, Prometheus metrics, and incident analysis."""

from __future__ import annotations

import logging
import time

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from ai_ops_agent.agent import analyze_incident, create_github_ticket, send_slack_alert

# Load local .env variables when running outside containers (no-op if absent).
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("ai_ops_agent.main")

app = FastAPI(
    title="AI Kubernetes Incident & Runbook Agent",
    description="Automated SRE root-cause analysis, Slack alerting, and GitHub ticketing service.",
    version="0.1.0",
)

# Prometheus metrics for Kubernetes and Grafana observability.
AGENT_INCIDENTS_TOTAL = Counter(
    "agent_incidents_total",
    "Total Kubernetes incidents analyzed by the AI Ops agent.",
    labelnames=["namespace"],
)
AGENT_ANALYSIS_DURATION_SECONDS = Histogram(
    "agent_analysis_duration_seconds",
    "End-to-end duration in seconds of incident analysis requests.",
)


class AnalyzeRequest(BaseModel):
    """Input payload describing a failing Kubernetes pod."""

    pod_name: str = Field(min_length=1, max_length=253)
    namespace: str = Field(default="default", min_length=1, max_length=63)
    logs: str = Field(min_length=1, max_length=20000)


class AnalyzeResponse(BaseModel):
    """Structured incident diagnosis and downstream notification results."""

    pod_name: str
    namespace: str
    diagnosis: str
    slack_notified: bool
    github_issue_url: str | None
    duration_seconds: float


@app.get("/health", tags=["probes"])
def health() -> dict[str, str]:
    """Liveness and readiness probe endpoint."""
    return {"status": "healthy"}


@app.get("/metrics", tags=["observability"])
def metrics() -> Response:
    """Expose Prometheus metrics in text exposition format."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/analyze", response_model=AnalyzeResponse, tags=["incidents"])
def analyze(request: AnalyzeRequest) -> AnalyzeResponse:
    """Analyze pod logs, emit alerts/tickets if configured, and record Prometheus metrics."""
    started = time.perf_counter()
    try:
        diagnosis = analyze_incident(
            pod_name=request.pod_name,
            namespace=request.namespace,
            logs=request.logs,
        )
    except RuntimeError as exc:
        logger.error("Incident analysis error for %s/%s: %s", request.namespace, request.pod_name, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    slack_notified = send_slack_alert(pod_name=request.pod_name, diagnosis=diagnosis)
    github_issue_url = create_github_ticket(
        pod_name=request.pod_name,
        namespace=request.namespace,
        diagnosis=diagnosis,
    )

    duration = round(time.perf_counter() - started, 4)
    AGENT_INCIDENTS_TOTAL.labels(namespace=request.namespace).inc()
    AGENT_ANALYSIS_DURATION_SECONDS.observe(duration)

    logger.info(
        "Analyzed incident pod=%s namespace=%s slack=%s github=%s duration=%.4fs",
        request.pod_name,
        request.namespace,
        slack_notified,
        bool(github_issue_url),
        duration,
    )

    return AnalyzeResponse(
        pod_name=request.pod_name,
        namespace=request.namespace,
        diagnosis=diagnosis,
        slack_notified=slack_notified,
        github_issue_url=github_issue_url,
        duration_seconds=duration,
    )
