# OpsDoc Copilot — AI Engineering Assistant (Application Handover Spec)

> **From:** AI Application Development Team  
> **To:** DevOps / Platform Engineering Team  
> **Status:** Application logic complete & frozen for productionization

## 1. Purpose
**OpsDoc Copilot** is a standalone, AWS-independent AI assistant built with **Python**, **FastAPI**, and **LangGraph**. It answers engineering and SRE questions by combining local Markdown documentation search (RAG) and diagnostic tools with **Jarvislabs** LLM inference.

## 2. Project Structure
```text
.
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI entrypoint (/healthz, /readyz, /api/v1/ask, /api/v1/stats)
│   ├── agent.py           # LangGraph StateGraph workflow
│   ├── llm.py             # Jarvislabs OpenAI-compatible client + offline mock mode
│   ├── rag.py             # Local Markdown chunking & similarity search
│   ├── tools.py           # Diagnostic tools (knowledge search, runtime info, URL health)
│   ├── config.py          # Environment-driven Pydantic settings
│   └── logging_setup.py   # Structured JSON logs to stdout
├── docs/                  # Markdown knowledge base read at startup
├── tests/                 # Automated pytest suite
├── requirements.txt       # Pinned Python dependencies
└── .env.example           # Required & optional environment variables
```

## 3. Runtime Requirements (For Containerization & Deployment)
- **Python Version:** `3.11+` (verified on `3.13.3`)
- **HTTP Port:** `8000` (`APP_PORT`)
- **Startup Command:** `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- **Health Probes:**
  - **Liveness:** `GET /healthz` → returns `200 {"status": "ok"}`
  - **Readiness:** `GET /readyz` → returns `200 {"status": "ready"}` when `DOCS_DIR` contains `.md` files and `JARVISLABS_BASE_URL` is set (when `LLM_PROVIDER=jarvislabs`); otherwise returns `503`.
- **Logging:** Single-line JSON logs written directly to `stdout`.
- **External Network Dependency:** Outbound HTTPS (`443`) to `JARVISLABS_BASE_URL`.
- **Sensitive Variables:** `JARVISLABS_API_KEY` (must be injected via Secrets, never baked into images or committed to Git).

## 4. Environment Variables
| Variable | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `APP_ENV` | No | `local` | `local`, `staging`, or `production` |
| `APP_HOST` | No | `0.0.0.0` | Bind interface |
| `APP_PORT` | No | `8000` | HTTP port |
| `LOG_LEVEL` | No | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `DOCS_DIR` | No | `docs` | Path to Markdown knowledge base |
| `LLM_PROVIDER` | Yes | `mock` | `mock` (CI/smoke tests) or `jarvislabs` (live inference) |
| `JARVISLABS_BASE_URL` | When `jarvislabs` | `""` | OpenAI-compatible base URL (ending in `/v1`) |
| `JARVISLABS_API_KEY` | When `jarvislabs` | `""` | Jarvislabs bearer token (Secret) |
| `JARVISLABS_MODEL` | No | `Qwen/Qwen2.5-7B-Instruct` | Model served on Jarvislabs |
| `LLM_TIMEOUT_SECONDS` | No | `30.0` | HTTP timeout for LLM calls |

## 5. Local Verification Commands
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest -v
uvicorn app.main:app --reload
```
Open interactive API docs at `http://127.0.0.1:8000/docs`.
