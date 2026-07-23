# 功能：通过可选 sentence-transformers CrossEncoder 对检索候选执行本地精排。
"""Optional local Cross-Encoder reranker."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from agent_mini.core.types import RetrievalResult, TraceContext
from agent_mini.libs.reranker.base import BaseReranker


class CrossEncoderReranker(BaseReranker):
    """Lazily loads a local Cross-Encoder and ranks query-document pairs."""

    def __init__(
        self,
        *,
        model_name: str,
        max_length: int = 512,
        model: Any | None = None,
    ) -> None:
        if not model_name:
            raise ValueError("Cross-Encoder model_name is required.")
        if max_length < 1:
            raise ValueError("max_length must be greater than zero.")
        self.model_name = model_name
        self.max_length = max_length
        self._model = model

    def rerank(
        self,
        query: str,
        candidates: list[RetrievalResult],
        trace: TraceContext | None = None,
    ) -> list[RetrievalResult]:
        del trace
        if not candidates:
            return []
        scores = self._model_or_load().predict(
            [(query, candidate.text) for candidate in candidates]
        )
        if len(scores) != len(candidates):
            raise ValueError("Cross-Encoder returned a score count that does not match candidates.")
        scored = [
            (index, replace(candidate, rerank_score=float(scores[index])))
            for index, candidate in enumerate(candidates)
        ]
        scored.sort(key=lambda item: (-float(item[1].rerank_score or 0.0), item[0]))
        return [candidate for _, candidate in scored]

    def _model_or_load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            raise RuntimeError(
                "Cross-Encoder reranking requires the agent-mini[rerank] extra."
            ) from exc
        self._model = CrossEncoder(self.model_name, max_length=self.max_length)
        return self._model
