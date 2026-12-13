"""HTTP dispatcher forwarding validated gateway requests to target agent services."""

from typing import Any

from fastapi import HTTPException, status
import httpx

from services.gateway.app.auth import AgentTarget


class AgentDispatcher:
    """Forwards authorized queries to triage-agent or remediation-agent."""

    def __init__(
        self,
        *,
        triage_url: str,
        remediation_url: str,
        timeout_seconds: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.triage_url = triage_url
        self.remediation_url = remediation_url
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client

    def dispatch(
        self,
        *,
        target_agent: AgentTarget,
        request_id: str,
        caller_user: str,
        caller_role: str,
        namespace: str,
        pod_name: str,
        prompt: str,
        approval_token: str | None,
    ) -> dict[str, Any]:
        """Call the target agent endpoint and propagate upstream policy errors safely."""
        endpoint = self.triage_url if target_agent == AgentTarget.TRIAGE else self.remediation_url
        payload = {
            "request_id": request_id,
            "caller_user": caller_user,
            "caller_role": caller_role,
            "namespace": namespace,
            "pod_name": pod_name,
            "prompt": prompt,
            "approval_token": approval_token,
        }
        try:
            if self._http_client is not None:
                resp = self._http_client.post(endpoint, json=payload)
            else:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(endpoint, json=payload)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Agent service '{target_agent.value}' is unreachable.",
            ) from exc

        if resp.status_code >= 400:
            detail = resp.json().get("detail", resp.text)
            raise HTTPException(status_code=resp.status_code, detail=detail)

        return dict(resp.json())
