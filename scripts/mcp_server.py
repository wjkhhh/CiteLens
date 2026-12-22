# 功能：启动 MCP Stdio Server，暴露只读检索/阅读工具、Resources 与 Prompts 协议能力。
from __future__ import annotations

import argparse
from collections.abc import Sequence

from agent_mini.runtime_config import harden_third_party_dotenv, load_runtime_settings

harden_third_party_dotenv()

from agent_mini.dashboard.services import DashboardService  # noqa: E402
from agent_mini.mcp import McpServer, run_stdio_server  # noqa: E402
from agent_mini.providers import create_retrieval_pipeline  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the CiteLens MCP Stdio Server.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_runtime_settings(args.settings, env_file=args.env_file)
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
