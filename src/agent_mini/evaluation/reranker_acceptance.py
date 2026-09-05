# 功能：基于固定候选 A/B 报告评估排序、延迟与 answerability 阈值是否可上线。
from __future__ import annotations

import math
from typing import Any

_QUALITY_METRICS = ("evidence_text_recall", "page_hit", "mrr")


def assess_reranker_bakeoff(
    report: dict[str, Any],
    *,
    current_threshold: float,
    max_p95_ms: float,
) -> dict[str, Any]:
    """Return a fail-closed acceptance decision for every reported strategy."""
    strategies = report.get("strategies")
    if not isinstance(strategies, list) or not strategies:
        raise ValueError("Bakeoff report must include strategies.")
    if not math.isfinite(current_threshold):
        raise ValueError("Current threshold must be finite.")
    if not math.isfinite(max_p95_ms) or max_p95_ms <= 0:
        raise ValueError("Maximum p95 latency must be positive and finite.")
    fusion = next(
        (
            strategy
            for strategy in strategies
            if isinstance(strategy, dict) and strategy.get("strategy") == "fusion"
        ),
        None,
    )
    if fusion is None:
        raise ValueError("Bakeoff report must include a fusion baseline.")
    baseline_cases = _case_signature(fusion)
    baseline_quality = _positive_quality(fusion)
    assessments = [
        _assess_strategy(
            strategy,
            baseline_cases=baseline_cases,
            baseline_quality=baseline_quality,
            current_threshold=current_threshold,
            max_p95_ms=max_p95_ms,
        )
        for strategy in strategies
    ]
    return {
        "schema": "agent-mini-reranker-acceptance-v1",
        "status": "ok",
        "current_threshold": current_threshold,
        "max_p95_ms": max_p95_ms,
        "fusion_positive_quality": baseline_quality,
        "accepted_strategies": [item["strategy"] for item in assessments if item["accepted"]],
        "strategies": assessments,
    }


def _assess_strategy(
    strategy: Any,
    *,
    baseline_cases: dict[str, bool],
    baseline_quality: dict[str, float],
    current_threshold: float,
    max_p95_ms: float,
) -> dict[str, Any]:
    if not isinstance(strategy, dict) or not isinstance(strategy.get("strategy"), str):
        raise ValueError("Every strategy must be a mapping with a name.")
    if _case_signature(strategy) != baseline_cases:
        raise ValueError("Every strategy must use the same labeled case set as fusion.")
    name = strategy["strategy"]
    quality = _positive_quality(strategy)
    p95_ms = _finite_number(strategy.get("latency_ms", {}).get("p95"), "p95 latency")
    threshold = strategy.get("threshold_calibration")
    if not isinstance(threshold, dict):
        raise ValueError("Every strategy must include threshold calibration.")
    threshold_status = str(threshold.get("status", "missing"))
    current_metrics = _threshold_metrics(strategy, current_threshold)

    if name == "fusion":
        return {
            "strategy": name,
            "accepted": False,
            "ranking_gate": True,
            "latency_gate": p95_ms <= max_p95_ms,
            "answerability_gate": False,
            "positive_quality": quality,
            "p95_ms": p95_ms,
            "threshold_status": threshold_status,
            "current_threshold_metrics": current_metrics,
            "recommended_threshold": current_threshold,
            "reasons": ["baseline_only"],
        }

    ranking_gate = all(
        quality[metric] + 1e-12 >= baseline_quality[metric] for metric in _QUALITY_METRICS
    )
    latency_gate = p95_ms <= max_p95_ms
    recommended = threshold.get("recommended_threshold")
    answerability_gate = threshold_status == "separable" and _threshold_separates_cases(
        strategy, recommended
    )
    reasons = []
    if not ranking_gate:
        reasons.append("ranking_regression")
    if not latency_gate:
        reasons.append("latency_budget_exceeded")
    if not answerability_gate:
        reasons.append("answerability_not_separable")
    accepted = ranking_gate and latency_gate and answerability_gate
    return {
        "strategy": name,
        "accepted": accepted,
        "ranking_gate": ranking_gate,
        "latency_gate": latency_gate,
        "answerability_gate": answerability_gate,
        "positive_quality": quality,
        "p95_ms": p95_ms,
        "threshold_status": threshold_status,
        "current_threshold_metrics": current_metrics,
        "recommended_threshold": float(recommended) if accepted else current_threshold,
        "reasons": reasons,
    }


def _case_signature(strategy: dict[str, Any]) -> dict[str, bool]:
    cases = strategy.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Every strategy must include case metrics.")
    signature: dict[str, bool] = {}
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("case_id"), str):
            raise ValueError("Every case must include a string case_id.")
        label = case.get("expected_answerable")
        if not isinstance(label, bool):
            raise ValueError("Every case must include an answerability label.")
        case_id = case["case_id"]
        if case_id in signature:
            raise ValueError("Every strategy case set must contain unique case IDs.")
        signature[case_id] = label
    return signature


def _positive_quality(strategy: dict[str, Any]) -> dict[str, float]:
    cases = strategy["cases"]
    positives = [case for case in cases if case.get("expected_answerable") is True]
    if not positives:
        raise ValueError("Every strategy must include positive cases.")
    result = {"count": float(len(positives))}
    for metric in _QUALITY_METRICS:
        result[metric] = sum(_finite_number(case.get(metric), metric) for case in positives) / len(
            positives
        )
    return result


def _threshold_separates_cases(strategy: dict[str, Any], threshold: Any) -> bool:
    if isinstance(threshold, bool) or not isinstance(threshold, int | float):
        return False
    threshold_value = float(threshold)
    if not math.isfinite(threshold_value):
        return False
    cases = strategy["cases"]
    scores = [case.get("confidence_score") for case in cases]
    if any(
        isinstance(score, bool)
        or not isinstance(score, int | float)
        or not math.isfinite(float(score))
        for score in scores
    ):
        return False
    positives = [float(case["confidence_score"]) for case in cases if case["expected_answerable"]]
    negatives = [
        float(case["confidence_score"]) for case in cases if not case["expected_answerable"]
    ]
    return bool(positives and negatives and max(negatives) < threshold_value <= min(positives))


def _threshold_metrics(
    strategy: dict[str, Any], current_threshold: float
) -> dict[str, float] | None:
    cases = strategy.get("cases", [])
    scores = [case.get("confidence_score") for case in cases]
    if not scores or any(
        isinstance(score, bool)
        or not isinstance(score, int | float)
        or not math.isfinite(float(score))
        for score in scores
    ):
        return None
    positives = [case for case in cases if case.get("expected_answerable") is True]
    negatives = [case for case in cases if case.get("expected_answerable") is False]
    if not positives or not negatives:
        return None
    positive_recall = sum(
        float(case["confidence_score"]) >= current_threshold for case in positives
    ) / len(positives)
    negative_rejection = sum(
        float(case["confidence_score"]) < current_threshold for case in negatives
    ) / len(negatives)
    return {
        "positive_recall": positive_recall,
        "negative_rejection_rate": negative_rejection,
        "balanced_accuracy": (positive_recall + negative_rejection) / 2,
    }


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be numeric.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite.")
    return result
