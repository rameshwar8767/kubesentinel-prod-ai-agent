# Runbook: API Timeouts and HTTP 502/504 Errors

## Symptoms
- Clients receive HTTP `502 Bad Gateway` or `504 Gateway Timeout` on `POST /api/v1/ask`.
- Application JSON logs show `event="agent_request_failed"` with `Jarvislabs inference request failed`.

## Common Causes
1. Upstream Jarvislabs GPU instance is paused or scaled to zero.
2. `LLM_TIMEOUT_SECONDS` is lower than cold-start model response latency.
3. Outbound egress from the container/cluster to `JARVISLABS_BASE_URL` is blocked by firewall or network policy.

## Troubleshooting Commands
- Check `/readyz` to verify configuration and loaded docs.
- Check `/api/v1/stats` for `requests_failed` spikes.
- Inspect container stdout logs for structured JSON `agent_request_failed` entries.
