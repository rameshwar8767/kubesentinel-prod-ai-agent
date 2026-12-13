---
doc_id: rb-oomkilled-001
title: OOMKilled and CrashLoopBackOff Triage Runbook
access_scope: all-agents
failure_signature: OOMKilled exit code 137 CrashLoopBackOff
---

# OOMKilled (Exit Code 137) & CrashLoopBackOff

## Symptoms
- Pod status shows `CrashLoopBackOff` or last termination reason `OOMKilled` with exit code `137`.
- Container logs end abruptly near configured memory limit (e.g., `248Mi / 256Mi`).

## Verification Steps (Read-Only Triage)
1. Inspect pod status and termination reason via `get_pod_status`.
2. Review container logs via `get_pod_logs` for memory allocation spikes before termination.
3. Confirm `BackOff` or `OOMKilling` events via `list_namespace_events`.

## Safe Remediation
- Temporary recovery: Invoke `remediation-agent` with a valid `approval_token` to restart the failing pod.
- Permanent fix: Increase `resources.limits.memory` in the deployment Helm values / Kustomize overlay and roll out via Argo CD.
