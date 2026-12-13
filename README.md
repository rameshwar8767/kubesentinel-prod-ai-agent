# KubeSentinel — Production-Grade Multi-Agent Kubernetes Operations Platform

KubeSentinel is an industry-oriented AI infrastructure project demonstrating how to deploy, isolate, govern, and observe multi-agent AI workloads on Kubernetes (Kind locally, Amazon EKS in AWS).

## Architecture Highlights
- **Private & Zero-Trust Deployment:** Private subnets, default-deny Kubernetes `NetworkPolicy`, non-root containers.
- **Per-Agent Identity & Attribution:** Separate Kubernetes `ServiceAccount`, RBAC roles, and AWS IAM Pod Identities for `triage-agent` (read-only) and `remediation-agent` (scoped operator).
- **MCP + RAG Integration:** Model Context Protocol server with tool-level authorization & K8s impersonation, backed by PostgreSQL + `pgvector` runbooks.
- **Full-Stack Observability & GitOps:** OpenTelemetry, Prometheus, Grafana, GitHub Actions (Gitleaks, Checkov, Trivy), and Argo CD.

## Quickstart (Current Milestone: Milestone 2 — Gateway)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r services/gateway/requirements.txt
uvicorn services.gateway.app.main:app --reload
```
