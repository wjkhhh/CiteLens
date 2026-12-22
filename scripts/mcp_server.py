# 功能：启动 MCP Stdio Server，支持外部客户端跨目录调用、UTF-8 传输与三类只读 MCP 能力。
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from agent_mini.runtime_config import harden_third_party_dotenv, load_runtime_settings

harden_third_party_dotenv()

from agent_mini.config import Settings  # noqa: E402
from agent_mini.dashboard.services import DashboardService  # noqa: E402
from agent_mini.mcp import McpServer, run_stdio_server  # noqa: E402
from agent_mini.providers import create_retrieval_pipeline  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the CiteLens MCP Stdio Server.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    return parser


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except OSError:
                pass


def _resolve_settings_path(raw_settings: str | None) -> str | None:
    if raw_settings:
        return raw_settings
    if not Path("config/settings.yaml").exists():
        repo_default = REPO_ROOT / "config" / "settings.yaml"
        if repo_default.is_file():
            return str(repo_default)
    return None


def _resolve_relative_runtime_dirs(settings: Settings) -> Settings:
    data_dir = settings.data_dir
    log_dir = settings.log_dir
    if not data_dir.is_absolute() and not data_dir.exists() and (REPO_ROOT / data_dir).exists():
        data_dir = (REPO_ROOT / data_dir).resolve()
        if not log_dir.is_absolute():
            log_dir = (REPO_ROOT / log_dir).resolve()
        return replace(settings, data_dir=data_dir, log_dir=log_dir)
    return settings


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8_stdio()
    args = build_parser().parse_args(argv)
    settings_path = _resolve_settings_path(args.settings)
    settings = _resolve_relative_runtime_dirs(
        load_runtime_settings(settings_path, env_file=args.env_file)
    )
    dashboard_service = DashboardService(settings)

    def get_doc_payload(document_id: str):
        res = dashboard_service.get_document(document_id)
        return res.payload if res.status == "ok" else None

    server = McpServer(
        lambda: create_retrieval_pipeline(settings),
        default_top_k=settings.retrieval_top_k,
        default_collection=settings.default_collection,
        list_documents_fn=dashboard_service.list_documents,
        get_document_fn=get_doc_payload,
    )
    return run_stdio_server(server)


if __name__ == "__main__":
    raise SystemExit(main())
