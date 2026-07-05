# 功能：定义检索候选重排组件的抽象接口。
"""Reranker abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod

from agent_mini.core.types import RetrievalResult, TraceContext


class BaseReranker(ABC):
    """Reorders retrieval candidates."""

    @abstractmethod
    def rerank(
        self,
        query: str,
        candidates: list[RetrievalResult],
        trace: TraceContext | None = None,
    ) -> list[RetrievalResult]:
        """Return candidates in reranked order."""
