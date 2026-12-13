"""Embedding adapters for deterministic local tests, Jarvislabs/vLLM, and AWS Bedrock."""

import hashlib
import json
import math
import re
from typing import Protocol

import httpx

from services.rag_indexer.app.config import RAGSettings

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class EmbeddingClient(Protocol):
    """Provider-agnostic text embedding interface."""

    def embed(self, text: str) -> list[float]: ...


def _l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return vector
    return [v / norm for v in vector]


class DeterministicEmbeddingClient:
    """Zero-dependency hashed-token embedding client for CI and offline local dev."""

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if (digest[4] % 2 == 0) else -1.0
            vec[bucket] += sign

        return _l2_normalize(vec)


class OpenAICompatibleEmbeddingClient:
    """Embedding client for Jarvislabs / Ollama / OpenAI-compatible /v1/embeddings."""

    def __init__(self, *, base_url: str, api_key: str, model: str, dimensions: int) -> None:
        if not base_url:
            raise ValueError("EMBEDDING_BASE_URL is required when EMBEDDING_PROVIDER=openai_compatible.")
        self.endpoint = f"{base_url.rstrip('/')}/embeddings"
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                self.endpoint,
                headers=headers,
                json={"model": self.model, "input": text},
            )
            resp.raise_for_status()
        embedding = [float(x) for x in resp.json()["data"][0]["embedding"]]
        return _l2_normalize(embedding[: self.dimensions])


class BedrockEmbeddingClient:
    """AWS Bedrock Titan embedding client authenticated via IAM Pod Identity."""

    def __init__(self, *, model: str, region: str, dimensions: int) -> None:
        import boto3

        self.model = model
        self.dimensions = dimensions
        self._client = boto3.client("bedrock-runtime", region_name=region)

    def embed(self, text: str) -> list[float]:
        resp = self._client.invoke_model(
            modelId=self.model,
            body=json.dumps({"inputText": text}),
        )
        data = json.loads(resp["body"].read())
        embedding = [float(x) for x in data["embedding"]]
        return _l2_normalize(embedding[: self.dimensions])


def build_embedding_client(settings: RAGSettings) -> EmbeddingClient:
    """Instantiate configured embedding provider."""
    if settings.embedding_provider == "openai_compatible":
        return OpenAICompatibleEmbeddingClient(
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
        )
    if settings.embedding_provider == "bedrock":
        return BedrockEmbeddingClient(
            model=settings.embedding_model,
            region=settings.aws_region,
            dimensions=settings.embedding_dimensions,
        )
    return DeterministicEmbeddingClient(dimensions=settings.embedding_dimensions)
