"""Kubernetes backend abstraction with simulated local mode and live SA impersonation."""

from dataclasses import dataclass, field
from typing import Any, Protocol


class K8sBackend(Protocol):
    """Interface for Kubernetes operations executed by MCP tools."""

    def get_pod_status(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]: ...

    def get_pod_logs(
        self, *, namespace: str, pod_name: str, tail_lines: int, impersonate_user: str
    ) -> dict[str, Any]: ...

    def list_namespace_events(self, *, namespace: str, impersonate_user: str) -> dict[str, Any]: ...

    def restart_pod(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]: ...


@dataclass
class SimulatedPod:
    """In-memory pod representation for zero-cost local development and unit testing."""

    name: str
    phase: str
    reason: str
    restarts: int
    logs: list[str] = field(default_factory=list)


class SimulatedK8sBackend:
    """Deterministic Kubernetes simulator for local development without a cluster."""

    def __init__(self) -> None:
        self._pods: dict[str, dict[str, SimulatedPod]] = {
            "demo-workloads": {
                "checkout-api": SimulatedPod(
                    name="checkout-api",
                    phase="Running",
                    reason="CrashLoopBackOff",
                    restarts=5,
                    logs=[
                        "2026-12-13T09:40:01Z INFO Starting checkout-api v1.4.2",
                        "2026-12-13T09:40:02Z WARN Memory usage reached 248Mi / 256Mi limit",
                        "2026-12-13T09:40:03Z ERROR Process terminated with exit code 137 (OOMKilled)",
                    ],
                ),
                "payment-worker": SimulatedPod(
                    name="payment-worker",
                    phase="Running",
                    reason="Healthy",
                    restarts=0,
                    logs=["2026-12-13T09:41:00Z INFO Worker polling queue successfully"],
                ),
            }
        }
        self._events: dict[str, list[dict[str, str]]] = {
            "demo-workloads": [
                {
                    "type": "Warning",
                    "reason": "BackOff",
                    "object": "pod/checkout-api",
                    "message": "Back-off restarting failed container checkout-api (last exit code 137 OOMKilled)",
                },
                {
                    "type": "Normal",
                    "reason": "Scheduled",
                    "object": "pod/payment-worker",
                    "message": "Successfully assigned demo-workloads/payment-worker to kind-worker",
                },
            ]
        }

    def get_pod_status(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]:
        pod = self._pods.get(namespace, {}).get(pod_name)
        if pod is None:
            return {"found": False, "namespace": namespace, "pod": pod_name, "impersonated_as": impersonate_user}
        return {
            "found": True,
            "namespace": namespace,
            "pod": pod.name,
            "phase": pod.phase,
            "reason": pod.reason,
            "restarts": pod.restarts,
            "impersonated_as": impersonate_user,
        }

    def get_pod_logs(
        self, *, namespace: str, pod_name: str, tail_lines: int, impersonate_user: str
    ) -> dict[str, Any]:
        pod = self._pods.get(namespace, {}).get(pod_name)
        if pod is None:
            return {"found": False, "namespace": namespace, "pod": pod_name, "logs": []}
        return {
            "found": True,
            "namespace": namespace,
            "pod": pod.name,
            "logs": pod.logs[-tail_lines:],
            "impersonated_as": impersonate_user,
        }

    def list_namespace_events(self, *, namespace: str, impersonate_user: str) -> dict[str, Any]:
        return {
            "namespace": namespace,
            "events": self._events.get(namespace, []),
            "impersonated_as": impersonate_user,
        }

    def restart_pod(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]:
        pod = self._pods.get(namespace, {}).get(pod_name)
        if pod is None:
            return {"restarted": False, "namespace": namespace, "pod": pod_name, "reason": "PodNotFound"}
        pod.reason = "RestartedByRemediationAgent"
        pod.restarts += 1
        pod.logs.append(f"INFO Pod deleted/restarted under Kubernetes identity {impersonate_user}")
        return {
            "restarted": True,
            "namespace": namespace,
            "pod": pod.name,
            "new_restart_count": pod.restarts,
            "impersonated_as": impersonate_user,
        }


class LiveK8sBackend:
    """Live Kubernetes API client using per-agent User Impersonation headers."""

    def __init__(self) -> None:
        from kubernetes import client, config

        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self._client = client

    def _api_for_agent(self, impersonate_user: str) -> Any:
        api_client = self._client.ApiClient()
        # Kubernetes API server logs this header as the acting identity in audit logs.
        api_client.default_headers["Impersonate-User"] = impersonate_user
        return self._client.CoreV1Api(api_client)

    def get_pod_status(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]:
        api = self._api_for_agent(impersonate_user)
        pod = api.read_namespaced_pod(name=pod_name, namespace=namespace)
        statuses = pod.status.container_statuses or []
        restarts = sum(cs.restart_count for cs in statuses)
        reason = "Healthy"
        for cs in statuses:
            if cs.state and cs.state.waiting and cs.state.waiting.reason:
                reason = cs.state.waiting.reason
            elif cs.last_state and cs.last_state.terminated and cs.last_state.terminated.reason:
                reason = cs.last_state.terminated.reason
        return {
            "found": True,
            "namespace": namespace,
            "pod": pod_name,
            "phase": pod.status.phase,
            "reason": reason,
            "restarts": restarts,
            "impersonated_as": impersonate_user,
        }

    def get_pod_logs(
        self, *, namespace: str, pod_name: str, tail_lines: int, impersonate_user: str
    ) -> dict[str, Any]:
        api = self._api_for_agent(impersonate_user)
        raw = api.read_namespaced_pod_log(name=pod_name, namespace=namespace, tail_lines=tail_lines)
        return {
            "found": True,
            "namespace": namespace,
            "pod": pod_name,
            "logs": raw.splitlines(),
            "impersonated_as": impersonate_user,
        }

    def list_namespace_events(self, *, namespace: str, impersonate_user: str) -> dict[str, Any]:
        api = self._api_for_agent(impersonate_user)
        events = api.list_namespaced_event(namespace=namespace)
        items = [
            {
                "type": ev.type or "Normal",
                "reason": ev.reason or "",
                "object": f"{ev.involved_object.kind}/{ev.involved_object.name}",
                "message": ev.message or "",
            }
            for ev in events.items[-20:]
        ]
        return {"namespace": namespace, "events": items, "impersonated_as": impersonate_user}

    def restart_pod(self, *, namespace: str, pod_name: str, impersonate_user: str) -> dict[str, Any]:
        api = self._api_for_agent(impersonate_user)
        api.delete_namespaced_pod(name=pod_name, namespace=namespace)
        return {
            "restarted": True,
            "namespace": namespace,
            "pod": pod_name,
            "impersonated_as": impersonate_user,
        }
