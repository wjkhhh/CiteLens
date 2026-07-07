# 功能：启动阶段 E MCP Stdio Server，暴露 query_knowledge_hub 工具。
from __future__ import annotations

from agent_mini.config import Settings
from agent_mini.mcp import McpServer, run_stdio_server
from agent_mini.providers import create_retrieval_pipeline


def main() -> int:
    settings = Settings.load()
    server = McpServer(
        lambda: create_retrieval_pipeline(settings),
        default_top_k=settings.retrieval_top_k,
        default_collection=settings.default_collection,
    )
    return run_stdio_server(server)


if __name__ == "__main__":
    raise SystemExit(main())
