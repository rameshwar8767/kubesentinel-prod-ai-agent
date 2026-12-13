"""Structured JSON logging to stdout for container and Kubernetes log aggregation."""

from datetime import UTC, datetime
import json
import logging
from typing import Any


def get_json_logger(name: str = "opsdoc.app", level: str = "INFO") -> logging.Logger:
    """Create or return a stdout JSON logger."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    return logger


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    """Emit a single-line JSON log record."""
    payload = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        **fields,
    }
    logger.info(json.dumps(payload, default=str, separators=(",", ":")))
