# 功能：显式预热本地 Cross-Encoder 模型并报告可用状态。
"""Warm the configured Cross-Encoder reranker without starting retrieval services."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.libs.reranker import CrossEncoderReranker
from agent_mini.providers import create_reranker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Warm the configured Cross-Encoder reranker.")
    parser.add_argument("--settings", type=Path, default=None, help="Optional settings YAML path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.load(args.settings)
    provider = settings.reranker_provider.lower()
    if provider not in {"cross_encoder", "cross-encoder", "crossencoder"}:
        print("FAIL: Reranker warm-up requires providers.reranker=cross_encoder.")
        return 2

    reranker = create_reranker(settings)
    if not isinstance(reranker, CrossEncoderReranker):
        print("FAIL: Reranker warm-up could not create a Cross-Encoder provider.")
        return 2

    started = time.perf_counter()
    try:
        state = reranker.warm_up(wait=True, retry_failed=True)
    except Exception as exc:
        print(f"FAIL: Reranker warm-up - {type(exc).__name__}: {exc}")
        return 1
    if state != "ready":
        print(f"FAIL: Reranker warm-up - state={state}")
        return 1

    elapsed_ms = (time.perf_counter() - started) * 1000
    print(
        "PASS: Reranker warm-up "
        f"- model={reranker.model_name} state={state} elapsed_ms={elapsed_ms:.1f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
