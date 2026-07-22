# 功能：实现可配置权重的 Reciprocal Rank Fusion 结果融合算法。
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from agent_mini.core.types import RetrievalResult


def reciprocal_rank_fusion(
    result_lists: list[list[RetrievalResult]],
    *,
    top_k: int,
    rank_constant: int = 60,
    weights: Sequence[float] | None = None,
) -> list[RetrievalResult]:
    if rank_constant < 1:
        raise ValueError("rank_constant must be greater than or equal to 1.")
    resolved_weights = _resolve_weights(result_lists, weights)
    scores: dict[str, float] = {}
    merged: dict[str, RetrievalResult] = {}

    for results, weight in zip(result_lists, resolved_weights, strict=True):
        for rank, result in enumerate(results, start=1):
            scores[result.chunk_id] = scores.get(result.chunk_id, 0.0) + weight / (
                rank_constant + rank
            )
            existing = merged.get(result.chunk_id)
            merged[result.chunk_id] = _merge_result(existing, result)

    fused = [replace(result, fusion_score=scores[result.chunk_id]) for result in merged.values()]
    fused.sort(key=lambda result: result.fusion_score or 0.0, reverse=True)
    return fused[:top_k]


def _resolve_weights(
    result_lists: list[list[RetrievalResult]], weights: Sequence[float] | None
) -> list[float]:
    resolved = (
        [1.0] * len(result_lists) if weights is None else [float(weight) for weight in weights]
    )
    if len(resolved) != len(result_lists):
        raise ValueError("weights must contain one value for each result list.")
    if any(weight < 0 for weight in resolved) or not any(resolved):
        raise ValueError("weights must be non-negative and include at least one positive value.")
    return resolved


def _merge_result(existing: RetrievalResult | None, incoming: RetrievalResult) -> RetrievalResult:
    if existing is None:
        return incoming
    dense_score = existing.dense_score if existing.dense_score is not None else incoming.dense_score
    sparse_score = (
        existing.sparse_score if existing.sparse_score is not None else incoming.sparse_score
    )
    return replace(existing, dense_score=dense_score, sparse_score=sparse_score)
