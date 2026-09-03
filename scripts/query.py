# 功能：提供阶段 D 本地知识库查询命令行入口，输出检索结果、引用和 no-answer 状态。
from __future__ import annotations

import argparse
from typing import Any

from agent_mini.runtime_config import (
    harden_third_party_dotenv,
    json_for_stdout,
    load_runtime_settings,
)

harden_third_party_dotenv()

from agent_mini.providers import create_retrieval_pipeline  # noqa: E402


def _warm_reranker_for_one_shot_query(pipeline: Any) -> None:
    """Wait for lazy rerankers because this CLI exits after a single query."""
    reranker = getattr(pipeline, "reranker", None)
    warm_up = getattr(reranker, "warm_up", None)
    if callable(warm_up):
        warm_up(wait=True, retry_failed=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Query the local RAG indexes.")
    parser.add_argument("--query", required=True, help="Question or search query.")
    parser.add_argument("--collection", default=None, help="Collection filter.")
    parser.add_argument("--top-k", type=int, default=None, help="Number of chunks to return.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_runtime_settings(args.settings, env_file=args.env_file)
    collection = args.collection or settings.default_collection
    top_k = args.top_k or settings.retrieval_top_k
    pipeline = create_retrieval_pipeline(settings)
    _warm_reranker_for_one_shot_query(pipeline)
    response = pipeline.query(args.query, top_k=top_k, collection=collection)
    print(json_for_stdout(response.to_dict()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
