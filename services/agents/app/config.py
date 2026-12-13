"""Environment-driven settings for KubeSentinel AI Agents."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Configuration for LLM provider, MCP endpoint, and agent identity."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "staging", "production"] = "local"
    agent_identity: Literal["all", "triage-agent", "remediation-agent"] = "all"

    llm_provider: Literal["mock", "openai_compatible", "bedrock"] = "mock"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "Qwen/Qwen2.5-7B-Instruct"
    llm_timeout_seconds: float = 30.0
    aws_region: str = "ap-south-1"

    mcp_server_url: str = "http://127.0.0.1:8001/mcp"
    rag_service_url: str = "http://127.0.0.1:8003/api/v1/rag/retrieve"
    rag_enabled: bool = True
    approval_secret: str = "local-dev-approval-secret-change-in-prod"


@lru_cache(maxsize=1)
def get_agent_settings() -> AgentSettings:
    """Return cached agent settings."""
    return AgentSettings()
