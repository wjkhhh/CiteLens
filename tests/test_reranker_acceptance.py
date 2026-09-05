# 功能：验证财务 reranker 验收门会阻止排序退化和不可分 answerability 阈值上线。
from __future__ import annotations

from agent_mini.evaluation.reranker_acceptance import assess_reranker_bakeoff


def _case(
    case_id: str,
    *,
    answerable: bool,
    evidence: float = 0.0,
    page_hit: float = 0.0,
    mrr: float = 0.0,
    score: float | None = None,
):
    return {
        "case_id": case_id,
        "category": "positive_original" if answerable else "negative_hard",
        "expected_answerable": answerable,
        "evidence_text_recall": evidence,
        "page_hit": page_hit,
        "mrr": mrr,
        "confidence_score": score,
    }


def _strategy(name, cases, *, p95=100.0, threshold=None):
    return {
        "strategy": name,
        "latency_ms": {"average": p95 / 2, "p95": p95},
        "threshold_calibration": threshold
        or {"status": "unsupported", "recommended_threshold": None},
        "cases": cases,
    }


def test_accepts_candidate_only_when_quality_latency_and_threshold_all_pass():
    fusion_cases = [
        _case("positive", answerable=True, evidence=0.5, page_hit=0.4, mrr=0.5),
        _case("negative", answerable=False),
    ]
    candidate_cases = [
        _case("positive", answerable=True, evidence=0.6, page_hit=0.5, mrr=0.6, score=0.8),
        _case("negative", answerable=False, score=0.2),
    ]
    report = {
        "strategies": [
            _strategy("fusion", fusion_cases),
            _strategy(
                "cross_encoder:test",
                candidate_cases,
                threshold={
                    "status": "separable",
                    "recommended_threshold": 0.5,
                    "positive_min": 0.8,
                    "negative_max": 0.2,
                },
            ),
        ]
    }

    result = assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=3000)

    candidate = result["strategies"][1]
    assert candidate["accepted"] is True
    assert candidate["recommended_threshold"] == 0.5
    assert candidate["current_threshold_metrics"] == {
        "positive_recall": 1.0,
        "negative_rejection_rate": 0.0,
        "balanced_accuracy": 0.5,
    }


def test_rejects_quality_regression_and_overlapping_scores_preserving_threshold():
    fusion_cases = [
        _case("positive", answerable=True, evidence=0.5, page_hit=0.4, mrr=0.5),
        _case("negative", answerable=False),
    ]
    candidate_cases = [
        _case("positive", answerable=True, evidence=0.4, page_hit=0.2, mrr=0.6, score=-4.0),
        _case("negative", answerable=False, score=6.0),
    ]
    report = {
        "strategies": [
            _strategy("fusion", fusion_cases),
            _strategy(
                "cross_encoder:test",
                candidate_cases,
                threshold={"status": "not_separable", "recommended_threshold": None},
            ),
        ]
    }

    result = assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=3000)

    candidate = result["strategies"][1]
    assert candidate["accepted"] is False
    assert candidate["recommended_threshold"] == -3.0
    assert "ranking_regression" in candidate["reasons"]
    assert "answerability_not_separable" in candidate["reasons"]
    assert candidate["current_threshold_metrics"]["balanced_accuracy"] == 0.0


def test_rejects_candidate_above_latency_budget():
    cases = [
        _case("positive", answerable=True, evidence=0.5, page_hit=0.4, mrr=0.5, score=0.8),
        _case("negative", answerable=False, score=0.2),
    ]
    report = {
        "strategies": [
            _strategy("fusion", cases),
            _strategy(
                "cross_encoder:slow",
                cases,
                p95=3001,
                threshold={"status": "separable", "recommended_threshold": 0.5},
            ),
        ]
    }

    candidate = assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=3000)[
        "strategies"
    ][1]

    assert candidate["accepted"] is False
    assert "latency_budget_exceeded" in candidate["reasons"]
