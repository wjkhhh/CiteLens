# 功能：提供阶段 D dense 和 sparse 检索器，封装底层向量库与 BM25 查询。
from __future__ import annotations

from typing import Any

from agent_mini.core.types import RetrievalResult
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.vector_store.base import BaseVectorStore


class DenseRetriever:
    """Runs vector search with the configured embedding provider."""

    def __init__(self, embedding: BaseEmbedding, vector_store: BaseVectorStore) -> None:
        self.embedding = embedding
        self.vector_store = vector_store

    def retrieve(
        self,
        query: str,
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        vector = self.embedding.embed_texts([query])[0]
        return self.vector_store.query(vector, top_k=top_k, filters=filters)


class SparseRetriever:
    """Runs BM25 search and applies lightweight metadata filtering."""

    def __init__(self, bm25: BM25Indexer) -> None:
        self.bm25 = bm25

    def retrieve(
        self,
        query: str,
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        candidates = self.bm25.query(query, top_k=max(top_k * 3, top_k))
        if filters:
            candidates = [
                candidate
                for candidate in candidates
                if _metadata_matches(candidate.metadata, filters)
            ]
        return candidates[:top_k]


def _metadata_matches(metadata: dict[str, Any], filters: dict[str, Any]) -> bool:
    return all(metadata.get(key) == value for key, value in filters.items())
