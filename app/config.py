"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Runtime settings for OpsDoc Copilot."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "opsdoc-copilot"
    app_env: Literal["local", "staging", "production"] = "local"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    docs_dir: str = "docs"

    llm_provider: Literal["mock", "jarvislabs"] = "mock"
    jarvislabs_base_url: str = ""
    jarvislabs_api_key: str = ""
    jarvislabs_model: str = "Qwen/Qwen2.5-7B-Instruct"
    llm_timeout_seconds: float = 30.0
    llm_max_tokens: int = 512

    enable_url_health_tool: bool = True
    url_check_timeout_seconds: float = 5.0


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached application settings."""
    return AppSettings()
