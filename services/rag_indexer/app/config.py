"""Environment-driven settings for KubeSentinel RAG Indexer & Retriever."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class RAGSettings(BaseSettings):
    """Configuration for vector backend, embeddings, and runbook paths."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "staging", "production"] = "local"
    rag_backend: Literal["memory", "pgvector"] = "memory"
    pgvector_dsn: str = "postgresql://kubesentinel:localdevpass@127.0.0.1:5432/kubesentinel"

    embedding_provider: Literal["deterministic", "openai_compatible", "bedrock"] = "deterministic"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = "nomic-embed-text"
    embedding_dimensions: int = 384
    aws_region: str = "ap-south-1"

    runbooks_dir: str = "runbooks"
    min_similarity: float = 0.15


@lru_cache(maxsize=1)
def get_rag_settings() -> RAGSettings:
    """Return cached RAG settings."""
    return RAGSettings()
