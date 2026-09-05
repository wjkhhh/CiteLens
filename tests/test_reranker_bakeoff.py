# 功能：验证 reranker A/B 使用严格、可复现且不重复召回的固定候选快照。
from __future__ import annotations

import json

import pytest

from agent_mini.core.types import RetrievalResult
from agent_mini.evaluation.finance_calibration import FinanceCalibrationCase
from agent_mini.evaluation.reranker_bakeoff import (
    SNAPSHOT_SCHEMA,
    CandidateSnapshot,
    CandidateSnapshotCase,
    capture_candidate_snapshot,
    load_candidate_snapshot,
    write_candidate_snapshot,
)
from agent_mini.retrieval.pipeline import RetrievalResponse


def _case(case_id: str = "finance-capex-original") -> FinanceCalibrationCase:
    return FinanceCalibrationCase(
        case_id=case_id,
        category="positive_original",
        query="What was FY2018 capital expenditure?",
        expected_answerable=True,
        expected_sources=["3M_2018_10K.pdf"],
        expected_evidence_texts=["Purchases of property, plant and equipment 1,577"],
        expected_pages=[60],
    )


def _candidates() -> list[RetrievalResult]:
    return [
        RetrievalResult(
            chunk_id="first",
            text="first text",
            metadata={"source": "other.pdf", "page": 2},
            dense_score=0.7,
            sparse_score=1.2,
            fusion_score=0.03,
        ),
        RetrievalResult(
            chunk_id="evidence",
            text="Purchases of property, plant and equipment 1,577",
            metadata={"source": "3M_2018_10K.pdf", "page": 60},
            dense_score=0.6,
            sparse_score=0.9,
            fusion_score=0.02,
        ),
    ]


class _Pipeline:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str | None]] = []

    def query(self, query: str, *, top_k: int, collection: str | None):
        self.calls.append((query, top_k, collection))
        return RetrievalResponse(
            query=query,
            answerable=True,
            results=_candidates(),
            citations=[],
        )


def test_capture_calls_pipeline_once_per_case_and_preserves_candidate_scores():
    pipeline = _Pipeline()

    snapshot = capture_candidate_snapshot(
        pipeline=pipeline,
        cases=[_case()],
        candidate_limit=20,
    )

    assert pipeline.calls == [("What was FY2018 capital expenditure?", 20, "public-financebench")]
    assert [item.chunk_id for item in snapshot.cases[0].candidates] == ["first", "evidence"]
    assert snapshot.cases[0].candidates[0].dense_score == 0.7
    assert snapshot.cases[0].candidates[0].fusion_score == 0.03


def test_snapshot_jsonl_round_trip_preserves_case_metadata_and_candidate_order(tmp_path):
    path = tmp_path / "snapshot.jsonl"
    snapshot = CandidateSnapshot(
        candidate_limit=20,
        cases=[CandidateSnapshotCase(case=_case(), candidates=_candidates())],
    )

    write_candidate_snapshot(path, snapshot)
    loaded = load_candidate_snapshot(path)

    assert loaded.candidate_limit == 20
    assert loaded.cases[0].case.case_id == "finance-capex-original"
    assert loaded.cases[0].case.category == "positive_original"
    assert [item.chunk_id for item in loaded.cases[0].candidates] == ["first", "evidence"]
    assert loaded.cases[0].candidates[1].metadata["page"] == 60


@pytest.mark.parametrize(
    "lines, message",
    [
        ([{"schema": "unknown", "candidate_limit": 20}], "Unsupported snapshot schema"),
        (
            [
                {"schema": SNAPSHOT_SCHEMA, "candidate_limit": 20},
                {"case": _case().to_payload(), "candidates": []},
                {"case": _case().to_payload(), "candidates": []},
            ],
            "Duplicate calibration case_id",
        ),
        (
            [
                {"schema": SNAPSHOT_SCHEMA, "candidate_limit": 20},
                {
                    "case": _case().to_payload(),
                    "candidates": [
                        _candidates()[0].to_dict(),
                        _candidates()[0].to_dict(),
                    ],
                },
            ],
            "Duplicate candidate chunk_id",
        ),
        (
            [
                {"schema": SNAPSHOT_SCHEMA, "candidate_limit": 20},
                {"case": _case().to_payload(), "candidates": {}},
            ],
            "candidates must be a list",
        ),
    ],
)
def test_snapshot_loader_rejects_invalid_or_ambiguous_payloads(tmp_path, lines, message):
    path = tmp_path / "invalid.jsonl"
    path.write_text(
        "\n".join(json.dumps(line) for line in lines) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=message):
        load_candidate_snapshot(path)
