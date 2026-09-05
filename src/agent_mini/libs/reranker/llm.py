# 功能：使用 OpenAI 兼容 LLM 对检索候选进行受约束的列表式精排。
"""LLM-backed listwise reranker with strict response validation."""

from __future__ import annotations

import json
from dataclasses import replace

from agent_mini.core.types import RetrievalResult, TraceContext
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.reranker.base import BaseReranker

RERANK_SYSTEM_PROMPT = (
    "You are a retrieval reranker. Rank candidates only by their usefulness for answering the "
    "question. Return strict JSON with exactly one field ranked_chunk_ids, containing every "
    "provided chunk_id exactly once, ordered from most to least relevant."
)


class LLMListwiseReranker(BaseReranker):
    """Uses an LLM to reorder a small, already retrieved candidate set."""

    def __init__(
        self,
        llm: BaseLLM,
        *,
        max_chunk_chars: int = 1200,
        max_format_retries: int = 1,
    ) -> None:
        if max_chunk_chars < 1:
            raise ValueError("max_chunk_chars must be greater than zero.")
        if max_format_retries < 0:
            raise ValueError("max_format_retries must be non-negative.")
        self.llm = llm
        self.max_chunk_chars = max_chunk_chars
        self.max_format_retries = max_format_retries

    def rerank(
        self,
        query: str,
        candidates: list[RetrievalResult],
        trace: TraceContext | None = None,
    ) -> list[RetrievalResult]:
        del trace
        if not candidates:
            return []

        candidate_ids = [candidate.chunk_id for candidate in candidates]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("Reranker candidates must have unique chunk_ids.")
        prompt = _build_rerank_prompt(query, candidates, max_chunk_chars=self.max_chunk_chars)
        for attempt in range(self.max_format_retries + 1):
            response = self.llm.generate(prompt, system_prompt=RERANK_SYSTEM_PROMPT)
            try:
                ranked_ids = _parse_ranked_chunk_ids(response, expected_ids=candidate_ids)
                break
            except ValueError:
                if attempt >= self.max_format_retries:
                    raise
                prompt = (
                    "Previous response was invalid. Return strict JSON with every candidate "
                    "chunk_id exactly once and no explanation.\n\n" + prompt
                )
        candidates_by_id = {candidate.chunk_id: candidate for candidate in candidates}
        count = len(ranked_ids)
        return [
            replace(candidates_by_id[chunk_id], rerank_score=(count - index) / count)
            for index, chunk_id in enumerate(ranked_ids)
        ]


def _build_rerank_prompt(
    query: str,
    candidates: list[RetrievalResult],
    *,
    max_chunk_chars: int,
) -> str:
    payload = [
        {
            "chunk_id": candidate.chunk_id,
            "source": candidate.metadata.get("source") or candidate.metadata.get("source_path"),
            "page": candidate.metadata.get("page"),
            "text": candidate.text[:max_chunk_chars],
        }
        for candidate in candidates
    ]
    return (
        "Question:\n"
        f"{query}\n\n"
        "Candidates:\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n\n"
        "Return only JSON in this form:\n"
        '{"ranked_chunk_ids": ["chunk_id_1", "chunk_id_2"]}'
    )


def _parse_ranked_chunk_ids(response: str, *, expected_ids: list[str]) -> list[str]:
    try:
        payload = json.loads(_strip_json_fence(response))
    except json.JSONDecodeError as exc:
        raise ValueError("Reranker response must contain ranked_chunk_ids JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Reranker response must contain ranked_chunk_ids JSON.")
    ranked_ids = payload.get("ranked_chunk_ids")
    if not isinstance(ranked_ids, list) or not all(isinstance(item, str) for item in ranked_ids):
        raise ValueError("Reranker response must contain ranked_chunk_ids JSON.")
    if len(ranked_ids) != len(expected_ids) or set(ranked_ids) != set(expected_ids):
        raise ValueError("Reranker ranked_chunk_ids must include every candidate exactly once.")
    if len(set(ranked_ids)) != len(ranked_ids):
        raise ValueError("Reranker ranked_chunk_ids must include every candidate exactly once.")
    return ranked_ids


def _strip_json_fence(value: str) -> str:
    stripped = value.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        stripped = stripped[3:-3].strip()
        if stripped.startswith("json"):
            stripped = stripped[4:].lstrip()
    return stripped
