# 功能：验证 LLM 重排器的请求约束、输出解析和异常防护。
"""Tests for the optional LLM listwise reranker."""

from __future__ import annotations

import pytest

from agent_mini.core.types import RetrievalResult
from agent_mini.libs.reranker.llm import LLMListwiseReranker


class StaticLLM:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[dict[str, str | None]] = []

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt})
        return self.response


def _candidates() -> list[RetrievalResult]:
    return [
        RetrievalResult(chunk_id="alpha", text="Alpha context", fusion_score=0.3),
        RetrievalResult(chunk_id="beta", text="Beta context", fusion_score=0.2),
        RetrievalResult(chunk_id="gamma", text="Gamma context", fusion_score=0.1),
    ]


def test_llm_listwise_reranker_reorders_candidates_and_sets_scores():
    llm = StaticLLM('{"ranked_chunk_ids": ["beta", "alpha", "gamma"]}')

    reranked = LLMListwiseReranker(llm).rerank("Which context is beta?", _candidates())

    assert [item.chunk_id for item in reranked] == ["beta", "alpha", "gamma"]
    assert [item.rerank_score for item in reranked] == [1.0, 2 / 3, 1 / 3]
    assert "beta" in llm.calls[0]["prompt"]
    assert "ranked_chunk_ids" in llm.calls[0]["prompt"]


@pytest.mark.parametrize(
    "response",
    [
        '{"ranked_chunk_ids": ["beta", "missing", "alpha"]}',
        '{"ranked_chunk_ids": ["beta", "beta", "alpha"]}',
        "not json",
    ],
)
def test_llm_listwise_reranker_rejects_invalid_or_incomplete_orders(response: str):
    with pytest.raises(ValueError, match="ranked_chunk_ids"):
        LLMListwiseReranker(StaticLLM(response)).rerank("question", _candidates())
