"""Environment-driven settings for the KubeSentinel MCP Server."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class MCPSettings(BaseSettings):
    """Configuration for MCP Kubernetes backend and policy boundaries."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "staging", "production"] = "local"
    k8s_backend: Literal["simulated", "kubernetes"] = "simulated"
    k8s_namespace_allowlist: str = "demo-workloads"
    approval_secret: str = "local-dev-approval-secret-change-in-prod"


@lru_cache(maxsize=1)
def get_mcp_settings() -> MCPSettings:
    """Return cached MCP settings."""
    return MCPSettings()
