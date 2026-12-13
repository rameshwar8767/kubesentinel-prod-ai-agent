"""HTTP JSON-RPC client for communicating with the KubeSentinel MCP Server."""

from typing import Any

import httpx


class MCPToolError(RuntimeError):
    """Raised when the MCP server rejects or fails a tool call."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class MCPClient:
    """Thin client enforcing explicit per-agent identity headers on every MCP call."""

    def __init__(
        self,
        *,
        mcp_url: str,
        agent_id: str,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.mcp_url = mcp_url
        self.agent_id = agent_id
        self._http_client = http_client

    def call_tool(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        caller_user: str,
        request_id: str,
        approval_token: str | None = None,
    ) -> dict[str, Any]:
        """Invoke a scoped MCP tool and return its structured JSON result."""
        headers = {
            "Content-Type": "application/json",
            "X-Agent-Identity": self.agent_id,
            "X-Caller-User": caller_user,
            "X-Request-ID": request_id,
        }
        if approval_token:
            headers["X-Approval-Token"] = approval_token

        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }

        if self._http_client is not None:
            response = self._http_client.post(self.mcp_url, headers=headers, json=payload)
        else:
            with httpx.Client(timeout=15.0) as client:
                response = client.post(self.mcp_url, headers=headers, json=payload)

        if response.status_code >= 400:
            detail = response.json().get("detail", response.text)
            raise MCPToolError(response.status_code, str(detail))

        body = response.json()
        return dict(body["result"]["structuredContent"])
