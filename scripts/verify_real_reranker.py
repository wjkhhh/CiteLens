# 功能：在已配置的真实 OpenAI 兼容 LLM 上验证受约束的 Top-M 精排调用。
"""Opt-in smoke verification for the real LLM reranker provider."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.core.types import RetrievalResult
from agent_mini.providers import create_reranker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify the configured LLM reranker.")
    parser.add_argument("--settings", type=Path, default=None, help="Optional settings YAML path.")
    return parser


def verify_real_reranker(settings: Settings) -> list[RetrievalResult]:
    reranker_settings = replace(settings, reranker_provider="llm")
    reranker = create_reranker(reranker_settings)
    candidates = [
        RetrievalResult(
            chunk_id="alpha",
            text="Alpha retrieval keeps candidate documents ordered for a user question.",
            metadata={"source": "alpha.pdf", "page": 1},
            fusion_score=0.2,
        ),
        RetrievalResult(
            chunk_id="beta",
            text="Beta describes a separate deployment checklist.",
            metadata={"source": "beta.pdf", "page": 1},
            fusion_score=0.3,
        ),
        RetrievalResult(
            chunk_id="gamma",
            text="Gamma contains unrelated archival notes.",
            metadata={"source": "gamma.pdf", "page": 1},
            fusion_score=0.1,
        ),
    ]
    reranked = reranker.rerank("Which candidate explains alpha retrieval ordering?", candidates)
    if {item.chunk_id for item in reranked} != {item.chunk_id for item in candidates}:
        raise RuntimeError("Real reranker response did not preserve the candidate set.")
    if any(item.rerank_score is None for item in reranked):
        raise RuntimeError("Real reranker response is missing normalized rerank scores.")
    return reranked


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.load(args.settings)
    if settings.llm_provider.lower() == "none":
        print("SKIP: Real reranker - LLM provider is not configured.")
        return 0
    try:
        reranked = verify_real_reranker(settings)
    except Exception as exc:
        print(f"FAIL: Real reranker - {type(exc).__name__}: {exc}")
        return 1
    chunk_ids = [item.chunk_id for item in reranked]
    scores = [item.rerank_score for item in reranked]
    print(f"PASS: Real reranker - order={chunk_ids} scores={scores}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
