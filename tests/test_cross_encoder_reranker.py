# 功能：验证本地 Cross-Encoder 重排器的排序、稳定性和延迟加载契约。
"""Tests for the optional local Cross-Encoder reranker."""

from __future__ import annotations

from agent_mini.config import Settings
from agent_mini.core.types import RetrievalResult
from agent_mini.libs.reranker.cross_encoder import CrossEncoderReranker
from agent_mini.providers.factory import create_reranker


class StaticCrossEncoder:
    def __init__(self, scores: list[float]) -> None:
        self.scores = scores
        self.calls: list[list[tuple[str, str]]] = []

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        self.calls.append(pairs)
        return self.scores


def test_cross_encoder_reranker_orders_scores_and_keeps_equal_scores_stable():
    model = StaticCrossEncoder([0.2, 0.9, 0.9])
    candidates = [
        RetrievalResult(chunk_id="alpha", text="alpha", fusion_score=0.3),
        RetrievalResult(chunk_id="beta", text="beta", fusion_score=0.2),
        RetrievalResult(chunk_id="gamma", text="gamma", fusion_score=0.1),
    ]

    reranked = CrossEncoderReranker(model_name="local-model", model=model).rerank(
        "question", candidates
    )

    assert [item.chunk_id for item in reranked] == ["beta", "gamma", "alpha"]
    assert [item.rerank_score for item in reranked] == [0.9, 0.9, 0.2]
    assert model.calls == [[("question", "alpha"), ("question", "beta"), ("question", "gamma")]]


def test_factory_creates_cross_encoder_without_loading_optional_model():
    reranker = create_reranker(
        Settings(
            reranker_provider="cross_encoder",
            reranker_model="local-model",
            reranker_max_length=256,
        )
    )

    assert isinstance(reranker, CrossEncoderReranker)
    assert reranker.model_name == "local-model"
    assert reranker.max_length == 256
