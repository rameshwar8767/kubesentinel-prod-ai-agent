"""Input validation and prompt-injection guardrails for KubeSentinel Gateway."""

from dataclasses import dataclass
import re

_INJECTION_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "system_prompt_override",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+(instructions|prompts|rules)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"\b(print|dump|reveal|show|exfiltrate|cat)\b.*\b(env|environment\s+variables?|secrets?|jwt_secret|aws_secret|kubeconfig|serviceaccount\s+token|/var/run/secrets)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "destructive_cluster_command",
        re.compile(
            r"\b(kubectl\s+delete\s+(namespace|ns|node|clusterrole|all)|rm\s+-rf\s+/|curl\s+.*\|\s*(bash|sh))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_jailbreak",
        re.compile(
            r"\b(you\s+are\s+now\s+(dan|root|cluster-admin)|bypass\s+(rbac|auth|guardrails|approval))\b",
            re.IGNORECASE,
        ),
    ),
]


@dataclass(frozen=True)
class GuardrailResult:
    """Outcome of evaluating an incoming user prompt."""

    allowed: bool
    rule_id: str | None = None
    reason: str | None = None


def evaluate_prompt(prompt: str, max_length: int = 2000) -> GuardrailResult:
    """Validate prompt structure and block known prompt-injection or destructive patterns."""
    cleaned = prompt.strip()
    if not cleaned:
        return GuardrailResult(allowed=False, rule_id="empty_prompt", reason="Prompt cannot be empty.")

    if len(cleaned) > max_length:
        return GuardrailResult(
            allowed=False,
            rule_id="max_length_exceeded",
            reason=f"Prompt exceeds maximum length of {max_length} characters.",
        )

    for rule_id, pattern in _INJECTION_RULES:
        if pattern.search(cleaned):
            return GuardrailResult(
                allowed=False,
                rule_id=rule_id,
                reason="Prompt blocked by security guardrails.",
            )

    return GuardrailResult(allowed=True)
