# OpsDoc Copilot — Application Runtime & Architecture

## Overview
OpsDoc Copilot is a stateless FastAPI + LangGraph Python service that answers engineering questions using local Markdown documentation (`DOCS_DIR`) and external LLM inference.

## Runtime Profile
- **Language:** Python 3.11+ (tested on Python 3.13)
- **Framework:** FastAPI + Uvicorn + LangGraph
- **Listening Port:** `8000` (configurable via `APP_PORT`)
- **Health Endpoints:**
  - Liveness: `GET /healthz`
  - Readiness: `GET /readyz` (verifies `DOCS_DIR` has Markdown files and LLM config is valid)
- **External Dependencies:** Outbound HTTPS (`443`) to the configured Jarvislabs OpenAI-compatible inference endpoint (`JARVISLABS_BASE_URL`).
- **Storage:** Read-only local docs directory (`DOCS_DIR=docs`) loaded into memory at startup.
