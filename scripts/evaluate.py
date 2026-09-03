# 功能：提供阶段 D golden test set 轻量评估命令行入口。
from __future__ import annotations

import argparse
from typing import Any

from agent_mini.runtime_config import (
    harden_third_party_dotenv,
    json_for_stdout,
    load_runtime_settings,
)

harden_third_party_dotenv()

from agent_mini.evaluation import evaluate_golden, load_golden_cases  # noqa: E402
from agent_mini.providers import (  # noqa: E402
    ProviderConfigError,
    create_quality_evaluator,
    create_retrieval_pipeline,
)


def _warm_reranker_for_evaluation(pipeline: Any) -> None:
    """Wait for lazy rerankers so every case uses one consistent ranking path."""
    reranker = getattr(pipeline, "reranker", None)
    warm_up = getattr(reranker, "warm_up", None)
    if callable(warm_up):
        warm_up(wait=True, retry_failed=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate retrieval against a golden JSONL file.")
    parser.add_argument("--golden", required=True, help="Golden JSONL file path.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    parser.add_argument("--top-k", type=int, default=None, help="Number of chunks to retrieve.")
    parser.add_argument(
        "--quality-provider",
        choices=("none", "ragas", "deepeval"),
        default="none",
        help="Optional generated-answer quality evaluator.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_runtime_settings(args.settings, env_file=args.env_file)
    pipeline = create_retrieval_pipeline(settings)
    _warm_reranker_for_evaluation(pipeline)
    cases = load_golden_cases(args.golden)
    quality_evaluator = None
    quality_skip_reason = None
    if args.quality_provider != "none":
        try:
            quality_evaluator = create_quality_evaluator(args.quality_provider, settings)
        except ProviderConfigError as exc:
            quality_skip_reason = str(exc)
    summary = evaluate_golden(
        pipeline=pipeline,
        cases=cases,
        top_k=args.top_k or settings.retrieval_top_k,
        quality_evaluator=quality_evaluator,
    )
    if quality_skip_reason is not None:
        summary["quality"] = {
            "provider": args.quality_provider,
            "status": "skip",
            "reason": quality_skip_reason,
        }
    print(json_for_stdout(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
