# 功能：验证阶段 E/G MCP handler 的协议响应、工具列表、工具调用、生成答案渲染和错误结构。
from __future__ import annotations

import io
import json

import pytest

from agent_mini.core.types import Citation, RetrievalResult
from agent_mini.mcp.server import McpServer, run_stdio_server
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


class ExplodingPipeline:
    def query(
        self,
        query: str,
        *,
        top_k: int = 5,
        collection: str | None = None,
    ) -> RetrievalResponse:
        raise RuntimeError("sensitive provider detail\nsecond line")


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
    assert [tool["name"] for tool in tools] == [
        "query_knowledge_hub",
        "list_collections",
        "get_document_summary",
    ]
    assert tools[0]["inputSchema"]["required"] == ["query"]
    assert tools[0]["inputSchema"]["properties"]["top_k"]["type"] == "integer"


def test_list_collections_and_get_document_summary_tools():
    docs = [
        {
            "document_id": "doc-1",
            "source_path": "data/uploads/cn-tech-docs/Hello_Algo_TS.pdf",
            "collection": "cn-tech-docs",
            "chunk_count": 12,
        }
    ]
    details = {
        "doc-1": {
            "manifest": {
                "document_id": "doc-1",
                "source_path": "data/uploads/cn-tech-docs/Hello_Algo_TS.pdf",
                "collection": "cn-tech-docs",
            },
            "chunks": [
                {
                    "chunk_id": "doc-1:0",
                    "text": "哈希表通过哈希函数映射键到数组桶位。",
                    "metadata": {"page": "1", "page_count": 359, "parser": "pymupdf"},
                }
            ],
        }
    }
    server = McpServer(
        lambda: FakePipeline(_answerable_response()),
        list_documents_fn=lambda coll: [d for d in docs if coll is None or d["collection"] == coll],
        get_document_fn=lambda doc_id: details.get(doc_id),
    )

    list_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "list_collections", "arguments": {"include_documents": True}},
        }
    )
    assert list_resp is not None
    listed = list_resp["result"]["structuredContent"]
    assert listed["collection_count"] == 1
    assert listed["collections"][0]["collection"] == "cn-tech-docs"
    assert listed["collections"][0]["documents"][0]["filename"] == "Hello_Algo_TS.pdf"

    summary_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "get_document_summary",
                "arguments": {"source": "Hello_Algo_TS.pdf", "max_chunks": 1},
            },
        }
    )
    assert summary_resp is not None
    summary = summary_resp["result"]["structuredContent"]
    assert summary["found"] is True
    assert summary["filename"] == "Hello_Algo_TS.pdf"
    assert summary["page_count"] == 359
    assert len(summary["excerpts"]) == 1
    assert "哈希表" in summary["excerpts"][0]["text"]

    missing_args = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "get_document_summary", "arguments": {}},
        }
    )
    assert missing_args is not None
    assert missing_args["error"]["code"] == -32602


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


def test_tools_call_renders_image_captions_in_markdown_and_structured_content():
    caption = {
        "image_id": "img-2",
        "page": 1,
        "source_ref": "images/2.png",
        "caption": "Alpha 检索流程图",
        "provider": "manual",
        "confidence": 0.9,
    }
    response = RetrievalResponse(
        query="alpha retrieval",
        answerable=True,
        results=[
            RetrievalResult(
                chunk_id="chunk-alpha",
                text="Alpha retrieval handbook.",
                metadata={
                    "source": "alpha.pdf",
                    "page": "1",
                    "image_captions": [caption],
                },
                fusion_score=0.25,
            )
        ],
        citations=[
            Citation(
                source="alpha.pdf",
                chunk_id="chunk-alpha",
                page="1",
                score=0.25,
                image_captions=[caption],
            )
        ],
    )
    server = McpServer(lambda: FakePipeline(response))

    message = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 34,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "alpha retrieval"},
            },
        }
    )

    result = message["result"]
    markdown = result["content"][0]["text"]
    assert "Image captions:" in markdown
    assert "img-2" in markdown
    assert "images/2.png" in markdown
    assert "Alpha 检索流程图" in markdown
    structured = result["structuredContent"]["citations"][0]["image_captions"][0]
    assert structured["image_id"] == "img-2"


def test_tools_call_prefers_generated_answer_in_markdown():
    pipeline = FakePipeline(_answerable_response(answer="Use the alpha retrieval handbook."))
    server = McpServer(lambda: pipeline)

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 33,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "alpha retrieval", "top_k": 1},
            },
        }
    )

    result = response["result"]
    markdown = result["content"][0]["text"]
    assert markdown.startswith("## Knowledge Hub Answer")
    assert "Use the alpha retrieval handbook." in markdown
    assert "chunk-alpha" in result["structuredContent"]["citations"][0]["chunk_id"]
    assert result["structuredContent"]["answer"] == "Use the alpha retrieval handbook."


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


@pytest.mark.parametrize("params", [None, []])
def test_params_must_be_an_object_when_provided(params):
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message(
        {"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": params}
    )

    assert response["error"] == {
        "code": -32602,
        "message": "JSON-RPC params must be an object.",
    }


@pytest.mark.parametrize("arguments", [None, []])
def test_tool_arguments_must_be_an_object_when_provided(arguments):
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "query_knowledge_hub", "arguments": arguments},
        }
    )

    assert response["error"] == {
        "code": -32602,
        "message": "Tool arguments must be an object.",
    }


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "query must be a non-empty string."),
        ({"query": "alpha", "top_k": 0}, "top_k must be greater than or equal to 1."),
        ({"query": "alpha", "top_k": True}, "top_k must be an integer."),
        ({"query": "alpha", "collection": 7}, "collection must be a string when provided."),
    ],
)
def test_tool_arguments_are_validated(arguments, message):
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "query_knowledge_hub", "arguments": arguments},
        }
    )

    assert response["error"] == {"code": -32602, "message": message}


def test_unknown_method_returns_method_not_found():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message({"jsonrpc": "2.0", "id": 7, "method": "missing"})

    assert response["error"] == {"code": -32601, "message": "Method not found: missing"}


def test_internal_error_is_redacted_and_reported():
    diagnostics: list[str] = []
    server = McpServer(ExplodingPipeline)

    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "query_knowledge_hub", "arguments": {"query": "alpha"}},
        },
        error_reporter=diagnostics.append,
    )

    assert response["error"] == {"code": -32603, "message": "Internal error."}
    assert diagnostics == ["RuntimeError: sensitive provider detail\\nsecond line"]


def test_stdio_returns_parse_errors_and_ignores_notifications():
    server = McpServer(lambda: FakePipeline(_answerable_response()))
    stdout = io.StringIO()
    stderr = io.StringIO()
    stdin = io.StringIO(
        "not-json\n"
        '["not", "an", "object"]\n'
        '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
    )

    exit_code = run_stdio_server(server, stdin=stdin, stdout=stdout, stderr=stderr)

    responses = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert exit_code == 0
    assert [response["error"]["code"] for response in responses] == [-32700, -32600]
    assert all(response["id"] is None for response in responses)
    assert stderr.getvalue() == ""


def test_stdio_writes_internal_diagnostics_only_to_stderr():
    server = McpServer(ExplodingPipeline)
    stdout = io.StringIO()
    stderr = io.StringIO()
    stdin = io.StringIO(
        '{"jsonrpc":"2.0","id":9,"method":"tools/call",'
        '"params":{"name":"query_knowledge_hub","arguments":{"query":"alpha"}}}\n'
    )

    exit_code = run_stdio_server(server, stdin=stdin, stdout=stdout, stderr=stderr)

    response = json.loads(stdout.getvalue())
    assert exit_code == 0
    assert response["error"] == {"code": -32603, "message": "Internal error."}
    assert "sensitive provider detail" not in stdout.getvalue()
    assert stderr.getvalue() == "RuntimeError: sensitive provider detail\\nsecond line\n"


def test_notifications_do_not_return_a_response():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})

    assert response is None


def _answerable_response(answer: str | None = None) -> RetrievalResponse:
    return RetrievalResponse(
        query="alpha retrieval",
        answerable=True,
        answer=answer,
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
