# 功能：在固定候选上离线评估 reranker 排序、延迟和 answerability 分数可分性。
from __future__ import annotations

import math
import time
from typing import Any

from agent_mini.libs.evaluator.lightweight import LightweightEvaluator
from agent_mini.libs.reranker.base import BaseReranker

from .reranker_bakeoff import CandidateSnapshot


def evaluate_reranker_strategy(
    snapshot: CandidateSnapshot,
    *,
    strategy_name: str,
    reranker: BaseReranker | None,
    top_k: int,
    score_threshold_supported: bool,
    rerank_top_m: int | None = None,
) -> dict[str, Any]:
    """Evaluate one ranking strategy without changing the fixed candidate snapshot."""
    if top_k < 1:
        raise ValueError("top_k must be greater than zero.")
    if rerank_top_m is not None and rerank_top_m < 1:
        raise ValueError("rerank_top_m must be greater than zero.")
    evaluator = LightweightEvaluator()
    case_metrics: list[dict[str, Any]] = []
    latencies_ms: list[float] = []
    threshold_samples: list[tuple[bool, float | None]] = []
    ppne_rank = None

    for item in snapshot.cases:
        started_at = time.perf_counter()
        candidates = list(item.candidates)
        rerank_count = min(rerank_top_m or len(candidates), len(candidates))
        ranked = (
            candidates
            if reranker is None
            else reranker.rerank(item.case.query, candidates[:rerank_count])
            + candidates[rerank_count:]
        )
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        latencies_ms.append(elapsed_ms)
        results = ranked[:top_k]
        metrics = evaluator.evaluate(
            query=item.case.query,
            results=results,
            expected_chunk_ids=item.case.expected_chunk_ids,
            expected_sources=item.case.expected_sources,
            expected_evidence_texts=item.case.expected_evidence_texts,
            expected_pages=item.case.expected_pages,
        )
        confidence_score = results[0].rerank_score if results else None
        metrics.update(
            {
                "case_id": item.case.case_id,
                "category": item.case.category,
                "expected_answerable": item.case.expected_answerable,
                "candidate_count": len(item.candidates),
                "confidence_score": confidence_score,
                "elapsed_ms": elapsed_ms,
            }
        )
        case_metrics.append(metrics)
        if score_threshold_supported:
            threshold_samples.append((item.case.expected_answerable, confidence_score))
        if item.case.case_id == "finance-ppne-original":
            ppne_rank = metrics.get("page_rank")

    return {
        "strategy": strategy_name,
        "case_count": len(case_metrics),
        "averages": _average_numeric_metrics(case_metrics),
        "latency_ms": _latency_summary(latencies_ms),
        "ppne_rank": ppne_rank,
        "threshold_calibration": calibrate_score_threshold(
            threshold_samples,
            supported=score_threshold_supported,
            unsupported_sample_count=len(case_metrics),
        ),
        "cases": case_metrics,
    }


def calibrate_score_threshold(
    samples: list[tuple[bool, float | None]],
    *,
    supported: bool,
    unsupported_sample_count: int | None = None,
) -> dict[str, Any]:
    """Recommend a midpoint only when every positive score exceeds every negative score."""
    sample_count = (
        unsupported_sample_count if unsupported_sample_count is not None else len(samples)
    )
    if not supported:
        return {
            "status": "unsupported",
            "recommended_threshold": None,
            "sample_count": sample_count,
        }
    if any(score is None or not math.isfinite(score) for _, score in samples):
        return {
            "status": "incomplete_scores",
            "recommended_threshold": None,
            "sample_count": len(samples),
        }
    positives = [float(score) for expected, score in samples if expected and score is not None]
    negatives = [float(score) for expected, score in samples if not expected and score is not None]
    if not positives or not negatives:
        return {
            "status": "insufficient_labels",
            "recommended_threshold": None,
            "sample_count": len(samples),
        }
    positive_min = min(positives)
    negative_max = max(negatives)
    if positive_min <= negative_max:
        return {
            "status": "not_separable",
            "positive_min": positive_min,
            "negative_max": negative_max,
            "recommended_threshold": None,
            "sample_count": len(samples),
        }
    threshold = (positive_min + negative_max) / 2
    correct = sum(
        (score >= threshold) == expected for expected, score in samples if score is not None
    )
    return {
        "status": "separable",
        "positive_min": positive_min,
        "negative_max": negative_max,
        "recommended_threshold": threshold,
        "accuracy": correct / len(samples),
        "sample_count": len(samples),
    }


def _latency_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"average": 0.0, "p95": 0.0}
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * 0.95) - 1)
    return {"average": sum(values) / len(values), "p95": ordered[index]}


def _average_numeric_metrics(metrics: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    for metric in metrics:
        for key, value in metric.items():
            if isinstance(value, int | float) and not isinstance(value, bool):
                totals[key] = totals.get(key, 0.0) + float(value)
                counts[key] = counts.get(key, 0) + 1
    return {key: totals[key] / counts[key] for key in sorted(totals)}
