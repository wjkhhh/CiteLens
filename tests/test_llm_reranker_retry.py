# 功能：验证 LLM 重排器仅对无效输出做一次严格格式纠错重试。
from __future__ import annotations

import pytest

from agent_mini.core.types import RetrievalResult
from agent_mini.libs.reranker.llm import LLMListwiseReranker


class _SequenceLLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.prompts = []

    def generate(self, prompt, *, system_prompt=None):
        del system_prompt
        self.prompts.append(prompt)
        return next(self.responses)


def _candidates():
    return [
        RetrievalResult(chunk_id="alpha", text="Alpha context", fusion_score=0.3),
        RetrievalResult(chunk_id="beta", text="Beta context", fusion_score=0.2),
    ]


def test_invalid_format_is_retried_once_with_stricter_instruction():
    llm = _SequenceLLM(
        [
            '{"ranked_chunk_ids": ["alpha"]}',
            '{"ranked_chunk_ids": ["beta", "alpha"]}',
        ]
    )

    ranked = LLMListwiseReranker(llm, max_format_retries=1).rerank("question", _candidates())

    assert [item.chunk_id for item in ranked] == ["beta", "alpha"]
    assert len(llm.prompts) == 2
    assert "Previous response was invalid" in llm.prompts[1]
    assert "Alpha context" in llm.prompts[1]


def test_invalid_format_still_fails_closed_after_retry_budget():
    llm = _SequenceLLM(
        [
            '{"ranked_chunk_ids": ["alpha"]}',
            '{"ranked_chunk_ids": ["alpha"]}',
        ]
    )

    with pytest.raises(ValueError, match="every candidate"):
        LLMListwiseReranker(llm, max_format_retries=1).rerank("question", _candidates())

    assert len(llm.prompts) == 2


def test_format_retry_budget_must_be_non_negative():
    with pytest.raises(ValueError, match="non-negative"):
        LLMListwiseReranker(_SequenceLLM([]), max_format_retries=-1)
