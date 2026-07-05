# 功能：实现保持候选顺序不变的默认空重排器。
"""No-op reranker."""

from __future__ import annotations

from agent_mini.core.types import RetrievalResult, TraceContext
from agent_mini.libs.reranker.base import BaseReranker


class NoneReranker(BaseReranker):
    """Keeps fusion order unchanged."""

    def rerank(
        self,
        query: str,
        candidates: list[RetrievalResult],
        trace: TraceContext | None = None,
    ) -> list[RetrievalResult]:
        return list(candidates)
