# 功能：提供阶段 C 前的 Chroma 向量存储占位类。
"""Chroma vector store placeholder."""

from __future__ import annotations

from typing import Any

from agent_mini.core.types import ChunkRecord, RetrievalResult
from agent_mini.libs.vector_store.base import BaseVectorStore


class ChromaStore(BaseVectorStore):
    """Placeholder for the Chroma-backed vector store added in the ingestion MVP."""

    def __init__(self, persist_dir: str = "data/db/chroma") -> None:
        self.persist_dir = persist_dir

    def upsert(self, records: list[ChunkRecord]) -> int:
        raise NotImplementedError("ChromaStore is implemented in phase C.")

    def query(
        self,
        vector: list[float],
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        raise NotImplementedError("ChromaStore is implemented in phase C.")

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        raise NotImplementedError("ChromaStore is implemented in phase C.")

    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        raise NotImplementedError("ChromaStore is implemented in phase C.")
