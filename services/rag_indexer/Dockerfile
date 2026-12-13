# Multi-stage hardened Dockerfile for KubeSentinel RAG Indexer & Retriever
FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY services/rag_indexer/requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install --retries 10 --default-timeout=60 -r requirements.txt

FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --gid 10001 appgroup && \
    useradd --uid 10001 --gid appgroup --shell /usr/sbin/nologin --create-home appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY services/__init__.py /app/services/__init__.py
COPY services/rag_indexer /app/services/rag_indexer
COPY runbooks /app/runbooks

RUN chown -R appuser:appgroup /app
USER 10001:10001

EXPOSE 8003
CMD ["uvicorn", "services.rag_indexer.app.main:app", "--host", "0.0.0.0", "--port", "8003"]
