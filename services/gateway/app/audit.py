"""Structured JSON audit logging for user and agent attribution."""

from datetime import UTC, datetime
import hashlib
import json
import logging
from typing import Literal


def _build_audit_logger() -> logging.Logger:
    logger = logging.getLogger("kubesentinel.audit")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


audit_logger = _build_audit_logger()


def record_audit_event(
    *,
    request_id: str,
    actor: str,
    role: str,
    target_agent: str,
    namespace: str,
    decision: Literal["allow", "deny"],
    reason: str,
    prompt: str,
) -> dict[str, str]:
    """Emit a structured JSON audit record with prompt digest for forensic traceability."""
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    event = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event_type": "gateway_agent_access",
        "request_id": request_id,
        "actor": actor,
        "role": role,
        "target_agent": target_agent,
        "target_namespace": namespace,
        "decision": decision,
        "reason": reason,
        "prompt_sha256": prompt_hash,
    }
    audit_logger.info(json.dumps(event, separators=(",", ":")))
    return event
