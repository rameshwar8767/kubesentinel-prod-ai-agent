"""Environment-driven settings for the KubeSentinel API Gateway."""

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_DEFAULT_SECRET = "local-dev-only-change-before-staging-32chars"


class GatewaySettings(BaseSettings):
    """Configuration for gateway authentication, rate limits, and guardrails."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "staging", "production"] = "local"
    log_level: str = "INFO"

    jwt_secret_key: str = _DEV_DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30

    rate_limit_requests: int = 20
    rate_limit_window_seconds: int = 60
    max_prompt_length: int = 2000

    triage_agent_url: str = "http://127.0.0.1:8002/api/v1/agents/triage"
    remediation_agent_url: str = "http://127.0.0.1:8002/api/v1/agents/remediate"
    agent_timeout_seconds: float = 30.0

    @model_validator(mode="after")
    def enforce_non_local_secret_safety(self) -> "GatewaySettings":
        """Fail closed if staging or production starts with a weak or default JWT key."""
        if self.environment != "local":
            if self.jwt_secret_key == _DEV_DEFAULT_SECRET or len(self.jwt_secret_key) < 32:
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a strong 32+ character secret outside local mode."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> GatewaySettings:
    """Return cached gateway settings."""
    return GatewaySettings()
