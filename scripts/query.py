# 功能：提供阶段 D 本地知识库查询命令行入口，输出检索结果、引用和 no-answer 状态。
from __future__ import annotations

import argparse
import json

from agent_mini.config import Settings
from agent_mini.providers import create_retrieval_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Query the local RAG indexes.")
    parser.add_argument("--query", required=True, help="Question or search query.")
    parser.add_argument("--collection", default=None, help="Collection filter.")
    parser.add_argument("--top-k", type=int, default=None, help="Number of chunks to return.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.load(args.settings)
    collection = args.collection or settings.default_collection
    top_k = args.top_k or settings.retrieval_top_k
    pipeline = create_retrieval_pipeline(settings)
    response = pipeline.query(args.query, top_k=top_k, collection=collection)
    print(json.dumps(response.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
