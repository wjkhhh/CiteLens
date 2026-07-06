# 功能：提供阶段 C/D 共用 provider 工厂后的非交互式文档摄取命令行入口。
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.providers import create_ingestion_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ingest one PDF into the local RAG indexes.")
    parser.add_argument("--path", required=True, help="PDF file path to ingest.")
    parser.add_argument("--collection", default=None, help="Target collection name.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.load(args.settings)
    collection = args.collection or settings.default_collection
    pipeline = create_ingestion_pipeline(settings)
    result = pipeline.run(Path(args.path), collection=collection)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
