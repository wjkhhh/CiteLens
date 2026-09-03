# 功能：定义检索与回答质量评估组件的抽象接口。
"""Evaluation abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from agent_mini.core.types import RetrievalResult


class BaseEvaluator(ABC):
    """Evaluates retrieval or answer quality."""

    @abstractmethod
    def evaluate(
        self,
        *,
        query: str,
        results: list[RetrievalResult],
        expected_chunk_ids: list[str] | None = None,
        expected_sources: list[str] | None = None,
        expected_evidence_texts: list[str] | None = None,
        expected_pages: list[int] | None = None,
        expected_answerable: bool | None = None,
        answered: bool | None = None,
    ) -> dict[str, Any]:
        """Return evaluation metrics."""
