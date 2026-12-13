"""Per-agent MCP tool authorization and namespace policy enforcement."""

from dataclasses import dataclass
import hmac

PROTECTED_NAMESPACES: frozenset[str] = frozenset(
    {
        "kube-system",
        "kube-public",
        "kube-node-lease",
        "kubesentinel-app",
        "kubesentinel-data",
        "observability",
        "argocd",
    }
)

# Strict least-privilege matrix: each logical agent can only invoke its permitted MCP tools.
AGENT_TOOL_ALLOWLIST: dict[str, frozenset[str]] = {
    "triage-agent": frozenset({"get_pod_status", "get_pod_logs", "list_namespace_events"}),
    "remediation-agent": frozenset({"get_pod_status", "restart_pod"}),
}

MUTATING_TOOLS: frozenset[str] = frozenset({"restart_pod"})

# Kubernetes ServiceAccount identities used for API Server impersonation in live clusters.
AGENT_SERVICE_ACCOUNTS: dict[str, str] = {
    "triage-agent": "system:serviceaccount:kubesentinel-app:sa-triage-agent",
    "remediation-agent": "system:serviceaccount:kubesentinel-app:sa-remediation-agent",
}


@dataclass(frozen=True)
class ToolPolicyDecision:
    """Result of evaluating an MCP tool invocation request."""

    allowed: bool
    reason: str
    impersonate_user: str | None = None


def evaluate_tool_policy(
    *,
    agent_id: str,
    tool_name: str,
    namespace: str,
    allowed_namespaces: set[str],
    approval_token: str | None,
    expected_approval_token: str,
) -> ToolPolicyDecision:
    """Enforce agent tool allowlist, protected-namespace guard, and mutation approval."""
    permitted_tools = AGENT_TOOL_ALLOWLIST.get(agent_id)
    if permitted_tools is None:
        return ToolPolicyDecision(allowed=False, reason=f"Unknown agent identity '{agent_id}'.")

    if tool_name not in permitted_tools:
        return ToolPolicyDecision(
            allowed=False,
            reason=f"Agent '{agent_id}' is not authorized to invoke tool '{tool_name}'.",
        )

    if namespace in PROTECTED_NAMESPACES or namespace not in allowed_namespaces:
        return ToolPolicyDecision(
            allowed=False,
            reason=f"Namespace '{namespace}' is outside the permitted scope for MCP tools.",
        )

    if tool_name in MUTATING_TOOLS:
        if not approval_token or not hmac.compare_digest(approval_token, expected_approval_token):
            return ToolPolicyDecision(
                allowed=False,
                reason=f"Mutating tool '{tool_name}' requires a valid approval token.",
            )

    return ToolPolicyDecision(
        allowed=True,
        reason="authorized",
        impersonate_user=AGENT_SERVICE_ACCOUNTS[agent_id],
    )
