# 功能：列出、受控下载并转换公开 PDF 基准数据集。
from __future__ import annotations

import argparse

from agent_mini.evaluation.public_benchmarks import (
    convert_public_benchmark,
    fetch_public_benchmark,
    list_public_benchmarks,
)
from agent_mini.runtime_config import json_for_stdout

_DATASETS = ("financebench", "mmlongbench-doc", "olmocr-bench")


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare an allowlisted public PDF benchmark.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List approved public benchmark sources.")

    fetch = commands.add_parser("fetch", help="Download a bounded subset and convert it.")
    fetch.add_argument("--dataset", required=True, choices=_DATASETS)
    fetch.add_argument("--limit", required=True, type=_positive_int, help="Maximum PDF count.")
    fetch.add_argument(
        "--max-total-mb",
        required=True,
        type=_positive_float,
        help="Hard cap for metadata and PDF downloads.",
    )
    fetch.add_argument("--output-dir", required=True)

    convert = commands.add_parser("convert", help="Convert an already downloaded source tree.")
    convert.add_argument("--dataset", required=True, choices=_DATASETS)
    convert.add_argument("--source-dir", required=True)
    convert.add_argument("--output-dir", required=True)
    convert.add_argument("--limit", required=True, type=_positive_int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            result = {"status": "ok", "datasets": list(list_public_benchmarks())}
        elif args.command == "fetch":
            summary = fetch_public_benchmark(
                dataset=args.dataset,
                output_dir=args.output_dir,
                limit=args.limit,
                max_total_bytes=int(args.max_total_mb * 1024 * 1024),
            )
            result = {"status": "ok", **summary}
        else:
            summary = convert_public_benchmark(
                dataset=args.dataset,
                source_dir=args.source_dir,
                output_dir=args.output_dir,
                limit=args.limit,
            )
            result = {"status": "ok", **summary}
    except Exception as exc:
        print(
            json_for_stdout(
                {
                    "status": "fail",
                    "reason": "public_benchmark_failed",
                    "error": exc.__class__.__name__,
                }
            )
        )
        return 1
    print(json_for_stdout(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
