# 功能：从本地 FinanceBench retrieval golden 生成正负平衡的校准 JSONL。
from __future__ import annotations

import argparse

from agent_mini.evaluation.finance_calibration import (
    build_finance_calibration_cases,
    write_finance_calibration_jsonl,
)
from agent_mini.evaluation.golden import load_golden_cases
from agent_mini.runtime_config import json_for_stdout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare a local FinanceBench calibration set.")
    parser.add_argument(
        "--source", required=True, help="Existing five-case retrieval golden JSONL."
    )
    parser.add_argument("--output", required=True, help="Output calibration JSONL path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cases = build_finance_calibration_cases(load_golden_cases(args.source))
        write_finance_calibration_jsonl(args.output, cases)
    except Exception as exc:
        print(
            json_for_stdout(
                {
                    "status": "fail",
                    "reason": "finance_calibration_failed",
                    "error": exc.__class__.__name__,
                }
            )
        )
        return 1
    print(
        json_for_stdout(
            {
                "status": "ok",
                "case_count": len(cases),
                "positive_count": sum(case.expected_answerable for case in cases),
                "negative_count": sum(not case.expected_answerable for case in cases),
                "output": args.output,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
