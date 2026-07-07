# 功能：接入 OpenAI-compatible Embedding API，支持 DashScope 等真实向量服务。
from __future__ import annotations

from typing import Any

from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.http import JsonHttpClient


class OpenAICompatibleEmbedding(BaseEmbedding):
    """Embedding provider for OpenAI-compatible /embeddings endpoints."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dimension: int | None = None,
        timeout: int = 30,
        http: Any | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Embedding api_key is required.")
        if not base_url:
            raise ValueError("Embedding base_url is required.")
        if not model:
            raise ValueError("Embedding model is required.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.model_name = f"openai-compatible:{model}"
        self.dimension = dimension
        self.timeout = timeout
        self.http = http or JsonHttpClient()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = self.http.request_json(
            "POST",
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={"model": self.model, "input": texts},
            timeout=self.timeout,
        )
        data = response.get("data")
        if not isinstance(data, list):
            raise ValueError("Embedding response must include a data list.")

        vectors: list[list[float]] = []
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("embedding"), list):
                raise ValueError("Embedding response item is missing embedding vector.")
            vector = [float(value) for value in item["embedding"]]
            if self.dimension is not None and len(vector) != self.dimension:
                raise ValueError(
                    f"Embedding dimension mismatch: expected {self.dimension}, got {len(vector)}."
                )
            vectors.append(vector)
        if len(vectors) != len(texts):
            raise ValueError(
                f"Embedding count mismatch: expected {len(texts)}, got {len(vectors)}."
            )
        return vectors
