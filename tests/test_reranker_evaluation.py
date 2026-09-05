# 功能：验证固定候选的离线重排指标、延迟统计和阈值可分性分析。
from __future__ import annotations

from dataclasses import replace

import pytest

from agent_mini.core.types import RetrievalResult
from agent_mini.evaluation.finance_calibration import FinanceCalibrationCase
from agent_mini.evaluation.reranker_bakeoff import CandidateSnapshot, CandidateSnapshotCase
from agent_mini.evaluation.reranker_evaluation import (
    calibrate_score_threshold,
    evaluate_reranker_strategy,
)


def _case(case_id: str = "finance-capex-original") -> FinanceCalibrationCase:
    return FinanceCalibrationCase(
        case_id=case_id,
        category="positive_original",
        query="What was FY2018 net PPNE?",
        expected_answerable=True,
        expected_sources=["3M_2018_10K.pdf"],
        expected_evidence_texts=["Property, plant and equipment net 8,738"],
        expected_pages=[58],
    )


def _candidates() -> list[RetrievalResult]:
    return [
        RetrievalResult(
            chunk_id="first",
            text="unrelated",
            metadata={"source": "3M_2018_10K.pdf", "page": 57},
            fusion_score=0.03,
        ),
        RetrievalResult(
            chunk_id="evidence",
            text="Property, plant and equipment net 8,738",
            metadata={"source": "3M_2018_10K.pdf", "page": 58},
            fusion_score=0.02,
        ),
    ]


class _EvidenceFirstReranker:
    def rerank(self, query, candidates, trace=None):
        del query, trace
        return [
            replace(candidate, rerank_score=0.8 if candidate.chunk_id == "evidence" else -0.2)
            for candidate in reversed(candidates)
        ]


def test_strategy_evaluation_reranks_fixed_candidates_and_reports_page_metrics(monkeypatch):
    times = iter([10.0, 10.01])
    monkeypatch.setattr(
        "agent_mini.evaluation.reranker_evaluation.time.perf_counter", lambda: next(times)
    )
    snapshot = CandidateSnapshot(
        candidate_limit=20,
        cases=[
            CandidateSnapshotCase(case=_case("finance-ppne-original"), candidates=_candidates())
        ],
    )

    summary = evaluate_reranker_strategy(
        snapshot,
        strategy_name="cross_encoder:test",
        reranker=_EvidenceFirstReranker(),
        top_k=3,
        score_threshold_supported=True,
    )

    assert summary["cases"][0]["top_chunk_id"] == "evidence"
    assert summary["cases"][0]["page_hit"] == 1.0
    assert summary["cases"][0]["page_rank"] == 1
    assert summary["cases"][0]["confidence_score"] == 0.8
    assert summary["ppne_rank"] == 1
    assert summary["latency_ms"]["p95"] == pytest.approx(10.0)


def test_fusion_strategy_preserves_snapshot_order_and_skips_score_calibration():
    snapshot = CandidateSnapshot(
        candidate_limit=20,
        cases=[CandidateSnapshotCase(case=_case(), candidates=_candidates())],
    )

    summary = evaluate_reranker_strategy(
        snapshot,
        strategy_name="fusion",
        reranker=None,
        top_k=1,
        score_threshold_supported=False,
    )

    assert summary["cases"][0]["top_chunk_id"] == "first"
    assert summary["threshold_calibration"]["status"] == "unsupported"


def test_strategy_evaluation_reranks_only_top_m_and_preserves_remaining_order():
    received: list[list[str]] = []

    class _RecordingReranker:
        def rerank(self, query, candidates, trace=None):
            del query, trace
            received.append([candidate.chunk_id for candidate in candidates])
            return list(reversed(candidates))

    candidates = [
        RetrievalResult(
            chunk_id=f"candidate-{index}",
            text=f"candidate {index}",
            metadata={"source": "3M_2018_10K.pdf", "page": index},
        )
        for index in range(1, 16)
    ]
    snapshot = CandidateSnapshot(
        candidate_limit=15,
        cases=[
            CandidateSnapshotCase(
                case=replace(_case(), expected_pages=[9]),
                candidates=candidates,
            )
        ],
    )

    summary = evaluate_reranker_strategy(
        snapshot,
        strategy_name="cross_encoder:test",
        reranker=_RecordingReranker(),
        top_k=10,
        score_threshold_supported=True,
        rerank_top_m=8,
    )

    assert received == [[f"candidate-{index}" for index in range(1, 9)]]
    assert summary["cases"][0]["page_rank"] == 9


def test_threshold_calibration_recommends_midpoint_only_for_separable_scores():
    result = calibrate_score_threshold(
        [(True, 0.8), (True, 0.6), (False, 0.1), (False, 0.4)],
        supported=True,
    )

    assert result == {
        "status": "separable",
        "positive_min": 0.6,
        "negative_max": 0.4,
        "recommended_threshold": 0.5,
        "accuracy": 1.0,
        "sample_count": 4,
    }


def test_threshold_calibration_refuses_overlapping_scores():
    result = calibrate_score_threshold(
        [(True, -5.0), (True, 0.2), (False, -6.0), (False, 1.1)],
        supported=True,
    )

    assert result["status"] == "not_separable"
    assert result["positive_min"] == -5.0
    assert result["negative_max"] == 1.1
    assert result["recommended_threshold"] is None


def test_threshold_calibration_is_unsupported_for_position_based_llm_scores():
    assert calibrate_score_threshold([(True, 1.0)], supported=False) == {
        "status": "unsupported",
        "recommended_threshold": None,
        "sample_count": 1,
    }
