# 功能：显式捕获 FinanceBench 固定候选并离线比较 fusion、CrossEncoder 与 LLM 重排。
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from agent_mini.runtime_config import (
    harden_third_party_dotenv,
    json_for_stdout,
    load_runtime_settings,
)

harden_third_party_dotenv()

from agent_mini.evaluation.finance_calibration import FinanceCalibrationCase  # noqa: E402
from agent_mini.evaluation.reranker_bakeoff import (  # noqa: E402
    apply_candidate_selection,
    capture_candidate_snapshot,
    load_candidate_snapshot,
    write_candidate_snapshot,
)
from agent_mini.evaluation.reranker_evaluation import (  # noqa: E402
    evaluate_reranker_strategy,
)
from agent_mini.libs.reranker import CrossEncoderReranker  # noqa: E402
from agent_mini.providers import create_reranker, create_retrieval_pipeline  # noqa: E402


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Capture and evaluate finance rerankers.")
    commands = parser.add_subparsers(dest="command", required=True)

    capture = commands.add_parser("capture", help="Retrieve and persist one fixed candidate set.")
    capture.add_argument("--golden", required=True)
    capture.add_argument("--snapshot", required=True)
    capture.add_argument("--settings", default=None)
    capture.add_argument("--env-file", default=None)
    capture.add_argument("--candidate-limit", type=_positive_int, default=20)

    evaluate = commands.add_parser("evaluate", help="Rerank a snapshot without re-retrieval.")
    evaluate.add_argument("--snapshot", required=True)
    evaluate.add_argument("--output", default=None)
    evaluate.add_argument("--settings", default=None)
    evaluate.add_argument("--env-file", default=None)
    evaluate.add_argument("--top-k", type=_positive_int, default=3)
    evaluate.add_argument("--cross-encoder-model", action="append", default=[])
    evaluate.add_argument("--max-length", type=_positive_int, default=512)
    evaluate.add_argument("--include-llm", action="store_true")
    evaluate.add_argument(
        "--candidate-selection-profile",
        choices=("none", "finance_period"),
        default="none",
    )
    evaluate.add_argument("--candidate-pool", type=_positive_int, default=None)
    evaluate.add_argument("--rank-constant", type=_positive_int, default=60)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "capture":
            result = _capture(args)
        else:
            result = _evaluate(args)
    except Exception as exc:
        print(
            json_for_stdout(
                {
                    "status": "fail",
                    "reason": "finance_reranker_evaluation_failed",
                    "error": exc.__class__.__name__,
                }
            )
        )
        return 1
    print(json_for_stdout(result))
    return 0


def _capture(args: argparse.Namespace) -> dict[str, Any]:
    settings = load_runtime_settings(args.settings, env_file=args.env_file)
    capture_settings = replace(
        settings,
        reranker_provider="none",
        reranker_top_m=args.candidate_limit,
        no_answer_min_score=0.0,
        no_answer_min_rerank_score=None,
        llm_answer_enabled=False,
        vision_enabled=False,
        retrieval_candidate_selection_profile="none",
        retrieval_candidate_selection_collections=(),
    )
    cases = _load_calibration_cases(args.golden)
    snapshot = capture_candidate_snapshot(
        pipeline=create_retrieval_pipeline(capture_settings),
        cases=cases,
        candidate_limit=args.candidate_limit,
    )
    write_candidate_snapshot(args.snapshot, snapshot)
    return {
        "status": "ok",
        "mode": "capture",
        "case_count": len(snapshot.cases),
        "candidate_limit": snapshot.candidate_limit,
        "snapshot": args.snapshot,
    }


def _evaluate(args: argparse.Namespace) -> dict[str, Any]:
    snapshot = load_candidate_snapshot(args.snapshot)
    if args.candidate_selection_profile == "finance_period" and args.candidate_pool is None:
        raise ValueError("candidate_pool is required for finance_period.")
    candidate_pool = args.candidate_pool or snapshot.candidate_limit
    snapshot = apply_candidate_selection(
        snapshot,
        profile=args.candidate_selection_profile,
        candidate_pool=candidate_pool,
        rank_constant=args.rank_constant,
    )
    if args.include_llm and args.candidate_selection_profile != "none":
        raise ValueError("LLM strategy is disabled for local candidate-selection bakeoffs.")
    strategies = [
        evaluate_reranker_strategy(
            snapshot,
            strategy_name="fusion",
            reranker=None,
            top_k=args.top_k,
            score_threshold_supported=False,
        )
    ]
    for model_name in args.cross_encoder_model:
        reranker = CrossEncoderReranker(model_name=model_name, max_length=args.max_length)
        state = reranker.warm_up(wait=True, retry_failed=True)
        if state != "ready":
            raise RuntimeError("CrossEncoder did not become ready.")
        strategies.append(
            evaluate_reranker_strategy(
                snapshot,
                strategy_name=f"cross_encoder:{model_name}",
                reranker=reranker,
                top_k=args.top_k,
                score_threshold_supported=True,
                rerank_top_m=8,
            )
        )
    if args.include_llm:
        settings = load_runtime_settings(args.settings, env_file=args.env_file)
        reranker = create_reranker(replace(settings, reranker_provider="llm"))
        strategies.append(
            evaluate_reranker_strategy(
                snapshot,
                strategy_name=f"llm:{settings.llm_model_id}",
                reranker=reranker,
                top_k=args.top_k,
                score_threshold_supported=False,
            )
        )
    report = {
        "schema": "agent-mini-reranker-bakeoff-v1",
        "snapshot": args.snapshot,
        "top_k": args.top_k,
        "candidate_selection": {
            "profile": args.candidate_selection_profile,
            "candidate_pool": candidate_pool,
            "rank_constant": args.rank_constant,
        },
        "strategies": strategies,
    }
    if args.output:
        _write_json(args.output, report)
    return {
        "status": "ok",
        "mode": "evaluate",
        "output": args.output,
        "strategies": [_strategy_summary(strategy) for strategy in strategies],
    }


def _load_calibration_cases(path: str | Path) -> list[FinanceCalibrationCase]:
    cases: list[FinanceCalibrationCase] = []
    seen: set[str] = set()
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError(f"Calibration line {line_number} must be a mapping.")
        case = _case_from_payload(payload, line_number=line_number)
        if case.case_id in seen:
            raise ValueError(f"Duplicate calibration case_id: {case.case_id}")
        seen.add(case.case_id)
        cases.append(case)
    if not cases:
        raise ValueError("Calibration set is empty.")
    return cases


def _case_from_payload(payload: dict[str, Any], *, line_number: int) -> FinanceCalibrationCase:
    strings = {}
    for name in ("case_id", "category", "query"):
        value = payload.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Calibration line {line_number} {name} must be non-empty.")
        strings[name] = value
    expected_answerable = payload.get("expected_answerable")
    if not isinstance(expected_answerable, bool):
        raise ValueError(f"Calibration line {line_number} expected_answerable must be boolean.")
    return FinanceCalibrationCase(
        **strings,
        expected_answerable=expected_answerable,
        collection=str(payload.get("collection") or "public-financebench"),
        expected_chunk_ids=_list_of(payload, "expected_chunk_ids", str, line_number),
        expected_sources=_list_of(payload, "expected_sources", str, line_number),
        expected_evidence_texts=_list_of(
            payload,
            "expected_evidence_texts",
            str,
            line_number,
        ),
        expected_pages=_list_of(payload, "expected_pages", int, line_number),
    )


def _list_of(
    payload: dict[str, Any],
    name: str,
    item_type: type,
    line_number: int,
) -> list[Any]:
    values = payload.get(name, [])
    if not isinstance(values, list) or any(
        isinstance(item, bool) or not isinstance(item, item_type) for item in values
    ):
        raise ValueError(f"Calibration line {line_number} {name} has invalid items.")
    return list(values)


def _write_json(path: str | Path, payload: dict[str, Any]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)


def _strategy_summary(strategy: dict[str, Any]) -> dict[str, Any]:
    return {
        "strategy": strategy["strategy"],
        "case_count": strategy["case_count"],
        "averages": strategy["averages"],
        "latency_ms": strategy["latency_ms"],
        "ppne_rank": strategy["ppne_rank"],
        "threshold_calibration": strategy["threshold_calibration"],
    }


if __name__ == "__main__":
    raise SystemExit(main())
