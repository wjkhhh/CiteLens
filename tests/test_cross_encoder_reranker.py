# 功能：验证本地 Cross-Encoder 重排器的排序、稳定性和延迟加载契约。
"""Tests for the optional local Cross-Encoder reranker."""

from __future__ import annotations

import threading

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import RetrievalResult
from agent_mini.libs.reranker import RerankerWarmingUpError
from agent_mini.libs.reranker.cross_encoder import CrossEncoderReranker
from agent_mini.providers.factory import create_reranker


class StaticCrossEncoder:
    def __init__(self, scores: list[float]) -> None:
        self.scores = scores
        self.calls: list[list[tuple[str, str]]] = []

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        self.calls.append(pairs)
        return self.scores


class BlockingLoader:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def __call__(self, model_name: str, max_length: int) -> StaticCrossEncoder:
        del model_name, max_length
        self.calls += 1
        self.started.set()
        assert self.release.wait(timeout=1)
        return StaticCrossEncoder([0.1, 0.9])


class FailingThenStaticLoader:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, model_name: str, max_length: int) -> StaticCrossEncoder:
        del model_name, max_length
        self.calls += 1
        if self.calls == 1:
            raise ValueError("model is unavailable")
        return StaticCrossEncoder([0.1, 0.9])


def _candidates() -> list[RetrievalResult]:
    return [
        RetrievalResult(chunk_id="alpha", text="alpha", fusion_score=0.3),
        RetrievalResult(chunk_id="beta", text="beta", fusion_score=0.2),
    ]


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


def test_first_rerank_starts_one_background_warmup_and_returns_immediately():
    loader = BlockingLoader()
    reranker = CrossEncoderReranker(model_name="local", loader=loader)

    with pytest.raises(RerankerWarmingUpError):
        reranker.rerank("question", _candidates())
    assert loader.started.wait(timeout=1)
    with pytest.raises(RerankerWarmingUpError):
        reranker.rerank("question", _candidates())
    assert loader.calls == 1
    assert reranker.warmup_state == "warming"
    loader.release.set()
    assert reranker.warm_up(wait=True) == "ready"


def test_rerank_uses_model_after_background_warmup_completes():
    loader = BlockingLoader()
    reranker = CrossEncoderReranker(model_name="local", loader=loader)

    with pytest.raises(RerankerWarmingUpError):
        reranker.rerank("question", _candidates())
    loader.release.set()

    assert reranker.warm_up(wait=True) == "ready"
    assert [item.chunk_id for item in reranker.rerank("question", _candidates())] == [
        "beta",
        "alpha",
    ]


def test_failed_warmup_requires_explicit_retry():
    loader = FailingThenStaticLoader()
    reranker = CrossEncoderReranker(model_name="local", loader=loader)

    assert reranker.warm_up(wait=True) == "failed"
    with pytest.raises(RuntimeError, match="warm-up failed") as exc_info:
        reranker.rerank("question", _candidates())
    assert isinstance(exc_info.value.__cause__, ValueError)
    assert reranker.warm_up(wait=False) == "failed"
    assert loader.calls == 1

    assert reranker.warm_up(wait=True, retry_failed=True) == "ready"
    assert loader.calls == 2


def test_injected_model_is_ready_without_starting_a_loader():
    model = StaticCrossEncoder([0.9, 0.1])
    loader = BlockingLoader()
    reranker = CrossEncoderReranker(model_name="local", model=model, loader=loader)

    assert reranker.warmup_state == "ready"
    assert reranker.warm_up(wait=True) == "ready"
    assert loader.calls == 0
