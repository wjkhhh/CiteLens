# 功能：定义向量化 Chunk 写入、查询、读取和删除的抽象接口。
"""Vector store abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from agent_mini.core.types import ChunkRecord, RetrievalResult


class BaseVectorStore(ABC):
    """Stores and retrieves vectorized chunks."""

    @abstractmethod
    def upsert(self, records: list[ChunkRecord]) -> int:
        """Insert or update chunk records and return the number of written records."""

    @abstractmethod
    def query(
        self,
        vector: list[float],
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        """Return vector search results."""

    @abstractmethod
    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        """Fetch records by chunk ids."""

    @abstractmethod
    def delete_by_ids(self, ids: list[str]) -> int:
        """Delete records by exact chunk ids and return the number found and deleted."""

    @abstractmethod
    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        """Delete records matching metadata filters."""
