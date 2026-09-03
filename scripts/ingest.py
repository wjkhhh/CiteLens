# 功能：提供阶段 C/D 共用 provider 工厂后的非交互式文档摄取命令行入口。
from __future__ import annotations

import argparse
from pathlib import Path

from agent_mini.runtime_config import (
    harden_third_party_dotenv,
    json_for_stdout,
    load_runtime_settings,
)

harden_third_party_dotenv()

from agent_mini.providers import create_ingestion_pipeline  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ingest one PDF into the local RAG indexes.")
    parser.add_argument("--path", required=True, help="PDF file path to ingest.")
    parser.add_argument("--collection", default=None, help="Target collection name.")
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
    pipeline = create_ingestion_pipeline(settings)
    result = pipeline.run(Path(args.path), collection=collection)
    print(json_for_stdout(result.to_dict()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
