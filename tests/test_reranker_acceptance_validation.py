# 功能：验证 reranker 验收门拒绝伪造阈值和不一致的 case 集。
from __future__ import annotations

import pytest

from agent_mini.evaluation.reranker_acceptance import assess_reranker_bakeoff


def _strategy(name, case_id, *, score, threshold):
    return {
        "strategy": name,
        "latency_ms": {"p95": 1.0},
        "threshold_calibration": threshold,
        "cases": [
            {
                "case_id": case_id,
                "expected_answerable": True,
                "evidence_text_recall": 1.0,
                "page_hit": 1.0,
                "mrr": 1.0,
                "confidence_score": score,
            },
            {
                "case_id": "negative",
                "expected_answerable": False,
                "evidence_text_recall": 0.0,
                "page_hit": 0.0,
                "mrr": 0.0,
                "confidence_score": 0.1,
            },
        ],
    }


@pytest.mark.parametrize("invalid", [True, float("nan"), float("inf")])
def test_rejects_invalid_recommended_threshold(invalid):
    report = {
        "strategies": [
            _strategy("fusion", "positive", score=None, threshold={"status": "unsupported"}),
            _strategy(
                "candidate",
                "positive",
                score=0.8,
                threshold={"status": "separable", "recommended_threshold": invalid},
            ),
        ]
    }

    result = assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=10)

    assert result["strategies"][1]["accepted"] is False


def test_recomputes_separation_instead_of_trusting_report_status():
    report = {
        "strategies": [
            _strategy("fusion", "positive", score=None, threshold={"status": "unsupported"}),
            _strategy(
                "candidate",
                "positive",
                score=0.0,
                threshold={"status": "separable", "recommended_threshold": 0.5},
            ),
        ]
    }

    result = assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=10)

    assert result["strategies"][1]["answerability_gate"] is False


def test_rejects_candidate_case_set_that_differs_from_fusion():
    report = {
        "strategies": [
            _strategy("fusion", "positive", score=None, threshold={"status": "unsupported"}),
            _strategy(
                "candidate",
                "different-positive",
                score=0.8,
                threshold={"status": "separable", "recommended_threshold": 0.5},
            ),
        ]
    }

    with pytest.raises(ValueError, match="case set"):
        assess_reranker_bakeoff(report, current_threshold=-3.0, max_p95_ms=10)
