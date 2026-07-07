# 功能：验证阶段 E MCP handler 的协议响应、工具列表、工具调用和错误结构。
from __future__ import annotations

from agent_mini.core.types import Citation, RetrievalResult
from agent_mini.mcp.server import McpServer
from agent_mini.retrieval.pipeline import RetrievalResponse


class FakePipeline:
    def __init__(self, response: RetrievalResponse) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    def query(
        self,
        query: str,
        *,
        top_k: int = 5,
        collection: str | None = None,
    ) -> RetrievalResponse:
        self.calls.append({"query": query, "top_k": top_k, "collection": collection})
        return self.response


def test_initialize_returns_server_capabilities():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        }
    )

    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 1
    assert response["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in response["result"]["capabilities"]
    assert response["result"]["serverInfo"]["name"] == "agent-mini"


def test_tools_list_exposes_query_knowledge_hub_schema():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})

    tools = response["result"]["tools"]
    assert tools[0]["name"] == "query_knowledge_hub"
    assert tools[0]["inputSchema"]["required"] == ["query"]
    assert tools[0]["inputSchema"]["properties"]["top_k"]["type"] == "integer"


def test_tools_call_returns_markdown_and_structured_citations():
    pipeline = FakePipeline(_answerable_response())
    server = McpServer(lambda: pipeline)

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "alpha retrieval", "top_k": 2, "collection": "manuals"},
            },
        }
    )

    result = response["result"]
    assert pipeline.calls == [{"query": "alpha retrieval", "top_k": 2, "collection": "manuals"}]
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert "alpha.pdf" in result["content"][0]["text"]
    assert result["structuredContent"]["answerable"] is True
    assert result["structuredContent"]["citations"][0]["chunk_id"] == "chunk-alpha"


def test_tools_call_returns_json_rpc_error_for_unknown_tool():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "unknown_tool", "arguments": {}},
        }
    )

    assert response["error"]["code"] == -32602
    assert "Unknown tool" in response["error"]["message"]


def test_notifications_do_not_return_a_response():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})

    assert response is None


def _answerable_response() -> RetrievalResponse:
    return RetrievalResponse(
        query="alpha retrieval",
        answerable=True,
        results=[
            RetrievalResult(
                chunk_id="chunk-alpha",
                text="Alpha retrieval handbook.",
                metadata={"source": "alpha.pdf", "page": "1"},
                fusion_score=0.25,
            )
        ],
        citations=[
            Citation(
                source="alpha.pdf",
                chunk_id="chunk-alpha",
                page="1",
                score=0.25,
                snippet="Alpha retrieval handbook.",
            )
        ],
    )
