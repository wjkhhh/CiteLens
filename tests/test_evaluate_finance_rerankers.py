# 功能：验证财务 reranker A/B CLI 的在线捕获与离线评估边界。
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.core.types import RetrievalResult
from agent_mini.evaluation.finance_calibration import FinanceCalibrationCase
from agent_mini.evaluation.reranker_bakeoff import (
    CandidateSnapshot,
    CandidateSnapshotCase,
    load_candidate_snapshot,
    write_candidate_snapshot,
)
from agent_mini.retrieval.pipeline import RetrievalResponse

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_finance_rerankers.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("evaluate_finance_rerankers", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _case() -> FinanceCalibrationCase:
    return FinanceCalibrationCase(
        case_id="finance-capex-original",
        category="positive_original",
        query="What was FY2018 capital expenditure?",
        expected_answerable=True,
        expected_sources=["3M_2018_10K.pdf"],
        expected_pages=[60],
    )


def _candidate() -> RetrievalResult:
    return RetrievalResult(
        chunk_id="capex",
        text="Purchases of PP&E were 1,577",
        metadata={"source": "3M_2018_10K.pdf", "page": 60},
        dense_score=0.8,
        fusion_score=0.03,
    )


def _write_calibration(path: Path) -> None:
    path.write_text(json.dumps(_case().to_payload()) + "\n", encoding="utf-8")


class _Pipeline:
    def query(self, query, *, top_k, collection):
        del top_k, collection
        return RetrievalResponse(
            query=query,
            answerable=True,
            results=[_candidate()],
            citations=[],
        )


def test_capture_forces_reranker_threshold_answer_and_vision_off(tmp_path, monkeypatch):
    module = _load_script()
    golden = tmp_path / "calibration.jsonl"
    snapshot = tmp_path / "snapshot.jsonl"
    _write_calibration(golden)
    received_settings = []
    source_settings = Settings(
        reranker_provider="cross_encoder",
        no_answer_min_score=0.45,
        no_answer_min_rerank_score=-3.0,
        llm_answer_enabled=True,
        vision_enabled=True,
        retrieval_candidate_selection_profile="finance_period",
        retrieval_candidate_selection_collections=("public-financebench",),
    )
    monkeypatch.setattr(module, "load_runtime_settings", lambda *args, **kwargs: source_settings)

    def create_pipeline(settings):
        received_settings.append(settings)
        return _Pipeline()

    monkeypatch.setattr(module, "create_retrieval_pipeline", create_pipeline)

    result = module.main(
        [
            "capture",
            "--golden",
            str(golden),
            "--snapshot",
            str(snapshot),
            "--candidate-limit",
            "20",
        ]
    )

    assert result == 0
    assert received_settings[0].reranker_provider == "none"
    assert received_settings[0].no_answer_min_score == 0.0
    assert received_settings[0].no_answer_min_rerank_score is None
    assert received_settings[0].llm_answer_enabled is False
    assert received_settings[0].vision_enabled is False
    assert received_settings[0].retrieval_candidate_selection_profile == "none"
    assert received_settings[0].retrieval_candidate_selection_collections == ()
    assert load_candidate_snapshot(snapshot).cases[0].candidates[0].chunk_id == "capex"


def test_fusion_evaluate_reads_snapshot_without_loading_settings_or_retrieval(
    tmp_path, monkeypatch
):
    module = _load_script()
    snapshot_path = tmp_path / "snapshot.jsonl"
    output_path = tmp_path / "report.json"
    write_candidate_snapshot(
        snapshot_path,
        CandidateSnapshot(
            candidate_limit=20,
            cases=[CandidateSnapshotCase(case=_case(), candidates=[_candidate()])],
        ),
    )
    monkeypatch.setattr(
        module,
        "load_runtime_settings",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("settings loaded")),
    )
    monkeypatch.setattr(
        module,
        "create_retrieval_pipeline",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("retrieval created")),
    )

    result = module.main(
        ["evaluate", "--snapshot", str(snapshot_path), "--output", str(output_path)]
    )

    assert result == 0
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert [strategy["strategy"] for strategy in report["strategies"]] == ["fusion"]


def test_evaluate_does_not_create_llm_reranker_without_explicit_flag(tmp_path, monkeypatch):
    module = _load_script()
    snapshot_path = tmp_path / "snapshot.jsonl"
    output_path = tmp_path / "report.json"
    write_candidate_snapshot(
        snapshot_path,
        CandidateSnapshot(
            candidate_limit=20,
            cases=[CandidateSnapshotCase(case=_case(), candidates=[_candidate()])],
        ),
    )
    monkeypatch.setattr(
        module,
        "create_reranker",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("LLM reranker created")),
    )

    assert (
        module.main(["evaluate", "--snapshot", str(snapshot_path), "--output", str(output_path)])
        == 0
    )


def test_evaluate_parser_accepts_literal_candidate_selection_controls():
    module = _load_script()

    args = module.build_parser().parse_args(
        [
            "evaluate",
            "--snapshot",
            "snapshot.jsonl",
            "--candidate-selection-profile",
            "finance_period",
            "--candidate-pool",
            "15",
            "--rank-constant",
            "60",
        ]
    )

    assert args.candidate_selection_profile == "finance_period"
    assert args.candidate_pool == 15
    assert args.rank_constant == 60


def test_finance_period_requires_an_explicit_candidate_pool(tmp_path, capsys):
    module = _load_script()
    snapshot_path = tmp_path / "snapshot.jsonl"
    write_candidate_snapshot(
        snapshot_path,
        CandidateSnapshot(
            candidate_limit=20,
            cases=[CandidateSnapshotCase(case=_case(), candidates=[_candidate()])],
        ),
    )

    assert (
        module.main(
            [
                "evaluate",
                "--snapshot",
                str(snapshot_path),
                "--candidate-selection-profile",
                "finance_period",
            ]
        )
        == 1
    )

    assert json.loads(capsys.readouterr().out)["error"] == "ValueError"


def test_finance_period_bakeoff_rejects_llm_without_creating_a_reranker(tmp_path, monkeypatch):
    module = _load_script()
    snapshot_path = tmp_path / "snapshot.jsonl"
    write_candidate_snapshot(
        snapshot_path,
        CandidateSnapshot(
            candidate_limit=20,
            cases=[CandidateSnapshotCase(case=_case(), candidates=[_candidate()])],
        ),
    )
    created = []
    monkeypatch.setattr(module, "create_reranker", lambda *args, **kwargs: created.append(True))

    assert (
        module.main(
            [
                "evaluate",
                "--snapshot",
                str(snapshot_path),
                "--candidate-selection-profile",
                "finance_period",
                "--candidate-pool",
                "15",
                "--include-llm",
            ]
        )
        == 1
    )

    assert created == []


def test_evaluate_shares_one_transformed_snapshot_and_records_selection_metadata(
    tmp_path, monkeypatch
):
    module = _load_script()
    snapshot_path = tmp_path / "snapshot.jsonl"
    output_path = tmp_path / "report.json"
    snapshot = CandidateSnapshot(
        candidate_limit=20,
        cases=[CandidateSnapshotCase(case=_case(), candidates=[_candidate()])],
    )
    write_candidate_snapshot(snapshot_path, snapshot)
    evaluated_snapshots = []

    def evaluate(snapshot, *, strategy_name, **kwargs):
        del kwargs
        evaluated_snapshots.append(snapshot)
        return {
            "strategy": strategy_name,
            "case_count": len(snapshot.cases),
            "averages": {},
            "latency_ms": {},
            "ppne_rank": None,
            "threshold_calibration": {},
            "cases": [],
        }

    class _CrossEncoder:
        def __init__(self, **kwargs):
            del kwargs

        def warm_up(self, **kwargs):
            del kwargs
            return "ready"

    monkeypatch.setattr(module, "evaluate_reranker_strategy", evaluate)
    monkeypatch.setattr(module, "CrossEncoderReranker", _CrossEncoder)
    monkeypatch.setattr(module, "load_runtime_settings", lambda *args, **kwargs: Settings())

    assert (
        module.main(
            [
                "evaluate",
                "--snapshot",
                str(snapshot_path),
                "--output",
                str(output_path),
                "--candidate-selection-profile",
                "finance_period",
                "--candidate-pool",
                "15",
                "--rank-constant",
                "60",
                "--cross-encoder-model",
                "local-model",
            ]
        )
        == 0
    )

    assert len(evaluated_snapshots) == 2
    assert all(item is evaluated_snapshots[0] for item in evaluated_snapshots)
    assert evaluated_snapshots[0].candidate_limit == 15
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["candidate_selection"] == {
        "profile": "finance_period",
        "candidate_pool": 15,
        "rank_constant": 60,
    }


def test_cli_reports_error_type_without_exposing_exception_message(tmp_path, capsys):
    module = _load_script()
    missing = tmp_path / "secret-api-key-value.jsonl"

    assert module.main(["evaluate", "--snapshot", str(missing)]) == 1

    output = json.loads(capsys.readouterr().out)
    assert output == {
        "status": "fail",
        "reason": "finance_reranker_evaluation_failed",
        "error": "FileNotFoundError",
    }
