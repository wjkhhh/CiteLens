# 功能：实现阶段 D 使用的 Reciprocal Rank Fusion 结果融合算法。
from __future__ import annotations

from dataclasses import replace

from agent_mini.core.types import RetrievalResult


def reciprocal_rank_fusion(
    result_lists: list[list[RetrievalResult]],
    *,
    top_k: int,
    rank_constant: int = 60,
) -> list[RetrievalResult]:
    scores: dict[str, float] = {}
    merged: dict[str, RetrievalResult] = {}

    for results in result_lists:
        for rank, result in enumerate(results, start=1):
            scores[result.chunk_id] = scores.get(result.chunk_id, 0.0) + 1.0 / (
                rank_constant + rank
            )
            existing = merged.get(result.chunk_id)
            merged[result.chunk_id] = _merge_result(existing, result)

    fused = [replace(result, fusion_score=scores[result.chunk_id]) for result in merged.values()]
    fused.sort(key=lambda result: result.fusion_score or 0.0, reverse=True)
    return fused[:top_k]


def _merge_result(existing: RetrievalResult | None, incoming: RetrievalResult) -> RetrievalResult:
    if existing is None:
        return incoming
    dense_score = existing.dense_score if existing.dense_score is not None else incoming.dense_score
    sparse_score = (
        existing.sparse_score if existing.sparse_score is not None else incoming.sparse_score
    )
    return replace(existing, dense_score=dense_score, sparse_score=sparse_score)
