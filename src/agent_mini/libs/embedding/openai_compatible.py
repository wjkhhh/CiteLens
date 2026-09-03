# 功能：接入 OpenAI-compatible Embedding API，并按可配置批次请求 DashScope 等真实向量服务。
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from agent_mini.external_config import validate_external_url
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.http import JsonHttpClient, JsonHttpError

_TRANSIENT_HTTP_STATUS_CODES = frozenset({408, 429})


class OpenAICompatibleEmbedding(BaseEmbedding):
    """Embedding provider for OpenAI-compatible /embeddings endpoints."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        dimension: int | None = None,
        batch_size: int = 10,
        timeout: int = 30,
        max_retries: int = 2,
        retry_backoff_seconds: float = 1.0,
        sleeper: Callable[[float], None] = time.sleep,
        http: Any | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Embedding api_key is required.")
        if not base_url:
            raise ValueError("Embedding base_url is required.")
        if not model:
            raise ValueError("Embedding model is required.")
        if batch_size <= 0:
            raise ValueError("Embedding batch_size must be positive.")
        if max_retries < 0:
            raise ValueError("Embedding max_retries must be non-negative.")
        if retry_backoff_seconds < 0:
            raise ValueError("Embedding retry_backoff_seconds must be non-negative.")
        self.api_key = api_key
        self.base_url = validate_external_url(base_url, field_name="Embedding base_url").rstrip("/")
        self.model = model
        self.model_name = f"openai-compatible:{model}"
        self.dimension = dimension
        self.batch_size = batch_size
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds
        self.sleeper = sleeper
        self.http = http or JsonHttpClient()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            response = self._request_batch(batch)
            vectors.extend(self._vectors_from_response(response, expected_count=len(batch)))
        return vectors

    def _request_batch(self, batch: list[str]) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                return self.http.request_json(
                    "POST",
                    f"{self.base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    payload={"model": self.model, "input": batch},
                    timeout=self.timeout,
                )
            except JsonHttpError as exc:
                if attempt >= self.max_retries or not _is_transient_error(exc):
                    raise
                self.sleeper(self.retry_backoff_seconds * (2**attempt))
        raise RuntimeError("Embedding retry loop exhausted unexpectedly.")

    def _vectors_from_response(
        self, response: dict[str, Any], *, expected_count: int
    ) -> list[list[float]]:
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
        if len(vectors) != expected_count:
            raise ValueError(
                f"Embedding count mismatch: expected {expected_count}, got {len(vectors)}."
            )
        return vectors


def _is_transient_error(error: JsonHttpError) -> bool:
    if error.reason in {"timeout", "url_error"}:
        return True
    if error.reason != "http_error" or error.status_code is None:
        return False
    return error.status_code in _TRANSIENT_HTTP_STATUS_CODES or error.status_code >= 500
