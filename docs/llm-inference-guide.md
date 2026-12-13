# Jarvislabs LLM Inference Integration Guide

OpsDoc Copilot integrates with **Jarvislabs** using the standard OpenAI-compatible Chat Completions API (`/v1/chat/completions`).

## Required Environment Variables for Live Inference
- `LLM_PROVIDER=jarvislabs`
- `JARVISLABS_BASE_URL=https://<your-jarvislabs-endpoint>/v1`
- `JARVISLABS_API_KEY=<secret-token>`
- `JARVISLABS_MODEL=Qwen/Qwen2.5-7B-Instruct`

## Cost Control Tip
Always use `LLM_PROVIDER=mock` during automated CI tests and container smoke checks. Switch to `LLM_PROVIDER=jarvislabs` when testing live model reasoning, and pause your Jarvislabs GPU instance when idle.
