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
    assert response["result"]["capabilities"] == {
        "tools": {},
        "resources": {},
        "prompts": {},
    }
    assert response["result"]["serverInfo"]["name"] == "agent-mini"


def test_tools_list_exposes_query_knowledge_hub_schema():
    server = McpServer(lambda: FakePipeline(_answerable_response()))

    response = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})

    tools = response["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        "query_knowledge_hub",
        "list_collections",
        "get_document_summary",
        "get_chunk_context",
        "get_document_pages",
    ]
    assert tools[0]["inputSchema"]["required"] == ["query"]
    assert tools[0]["inputSchema"]["properties"]["top_k"]["type"] == "integer"
    assert tools[0]["inputSchema"]["properties"]["source"]["type"] == "string"
    assert tools[0]["inputSchema"]["properties"]["document_id"]["type"] == "string"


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


def test_query_knowledge_hub_supports_single_document_source_and_document_id_filter(tmp_path):
    from agent_mini.core.types import ChunkRecord
    from agent_mini.ingestion.storage.bm25 import BM25Indexer
    from agent_mini.libs.embedding.hash import HashEmbedding
    from agent_mini.libs.vector_store.chroma import ChromaStore
    from agent_mini.retrieval.pipeline import RetrievalPipeline

    embedding = HashEmbedding(dimension=64)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    text_a = "NVIDIA FY2022 data center revenue grew strongly due to GPU demand."
    text_b = "Apple FY2022 services revenue reached a record high across devices."
    vectors = embedding.embed_texts([text_a, text_b])
    records = [
        ChunkRecord(
            chunk_id="doc-nvda:0",
            text=text_a,
            metadata={
                "source": "data/uploads/finance/NVIDIA_2022_10K.pdf",
                "page": 12,
                "collection": "finance",
            },
            embedding=vectors[0],
            embedding_model=embedding.model_name,
            embedding_dim=64,
        ),
        ChunkRecord(
            chunk_id="doc-aapl:0",
            text=text_b,
            metadata={
                "source": "data/uploads/finance/APPLE_2022_10K.pdf",
                "page": 25,
                "collection": "finance",
            },
            embedding=vectors[1],
            embedding_model=embedding.model_name,
            embedding_dim=64,
        ),
    ]
    vector_store.upsert(records)
    bm25.upsert(records)

    docs = [
        {
            "document_id": "doc-nvda",
            "source_path": "data/uploads/finance/NVIDIA_2022_10K.pdf",
            "collection": "finance",
            "chunk_count": 1,
            "chunk_ids": ["doc-nvda:0"],
        },
        {
            "document_id": "doc-aapl",
            "source_path": "data/uploads/finance/APPLE_2022_10K.pdf",
            "collection": "finance",
            "chunk_count": 1,
            "chunk_ids": ["doc-aapl:0"],
        },
    ]
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.0,
        min_sources=1,
    )
    server = McpServer(
        lambda: pipeline,
        list_documents_fn=lambda coll: [d for d in docs if coll is None or d["collection"] == coll],
    )

    # Filter by basename only (collection auto-inferred from matched doc)
    by_source = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "FY2022 revenue", "source": "APPLE_2022_10K.pdf"},
            },
        }
    )
    assert by_source is not None
    sc = by_source["result"]["structuredContent"]
    assert sc["answerable"] is True
    assert [item["chunk_id"] for item in sc["results"]] == ["doc-aapl:0"]

    # Filter by document_id
    by_id = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 22,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "FY2022 revenue", "document_id": "doc-nvda"},
            },
        }
    )
    assert by_id is not None
    sc_id = by_id["result"]["structuredContent"]
    assert [item["chunk_id"] for item in sc_id["results"]] == ["doc-nvda:0"]

    # Unknown document_id returns structured no-answer without crashing
    missing = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 23,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "FY2022 revenue", "document_id": "missing-id"},
            },
        }
    )
    assert missing is not None
    assert missing["result"]["structuredContent"]["answerable"] is False
    assert missing["result"]["structuredContent"]["no_answer_reason"] == "document_not_found"


def test_get_chunk_context_and_get_document_pages_tools():
    server = _rich_mcp_server()

    # 1. Expand neighbor context around middle chunk with window=1
    ctx_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 30,
            "method": "tools/call",
            "params": {
                "name": "get_chunk_context",
                "arguments": {"chunk_id": "doc-algo:1", "window": 1},
            },
        }
    )
    assert ctx_resp is not None
    ctx = ctx_resp["result"]["structuredContent"]
    assert ctx["found"] is True
    assert ctx["target_index"] == 1
    assert ctx["has_prev"] is False
    assert ctx["has_next"] is True
    assert [c["chunk_id"] for c in ctx["chunks"]] == ["doc-algo:0", "doc-algo:1", "doc-algo:2"]
    assert [c["is_target"] for c in ctx["chunks"]] == [False, True, False]
    assert "<!-- page:" not in ctx["chunks"][1]["text"]
    assert "**[Target]**" in ctx_resp["result"]["content"][0]["text"]

    # Invalid window -> -32602
    bad_win = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 31,
            "method": "tools/call",
            "params": {
                "name": "get_chunk_context",
                "arguments": {"chunk_id": "doc-algo:1", "window": 9},
            },
        }
    )
    assert bad_win is not None and bad_win["error"]["code"] == -32602

    # Missing chunk -> graceful found=False
    missing_ctx = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 32,
            "method": "tools/call",
            "params": {"name": "get_chunk_context", "arguments": {"chunk_id": "nope:99"}},
        }
    )
    assert missing_ctx is not None
    assert missing_ctx["result"]["structuredContent"]["found"] is False

    # 2. Read specific physical page range (includes cross-page chunk [2, 3])
    pages_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 33,
            "method": "tools/call",
            "params": {
                "name": "get_document_pages",
                "arguments": {"source": "Hello_Algo_TS.pdf", "start_page": 2, "end_page": 3},
            },
        }
    )
    assert pages_resp is not None
    pages_sc = pages_resp["result"]["structuredContent"]
    assert pages_sc["found"] is True
    assert [p["page"] for p in pages_sc["pages"]] == [2, 3]
    assert [c["chunk_id"] for c in pages_sc["pages"][0]["chunks"]] == ["doc-algo:1", "doc-algo:2"]
    assert [c["chunk_id"] for c in pages_sc["pages"][1]["chunks"]] == ["doc-algo:2", "doc-algo:3"]
    assert "### Page 2" in pages_resp["result"]["content"][0]["text"]
    assert "### Page 3" in pages_resp["result"]["content"][0]["text"]

    # Range > 5 pages -> -32602
    too_many = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 34,
            "method": "tools/call",
            "params": {
                "name": "get_document_pages",
                "arguments": {"source": "Hello_Algo_TS.pdf", "start_page": 1, "end_page": 10},
            },
        }
    )
    assert too_many is not None and too_many["error"]["code"] == -32602

    # Out-of-range page returns empty pages with min/max indexed page hints
    empty_page = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 35,
            "method": "tools/call",
            "params": {
                "name": "get_document_pages",
                "arguments": {"document_id": "doc-algo", "start_page": 99},
            },
        }
    )
    assert empty_page is not None
    empty_sc = empty_page["result"]["structuredContent"]
    assert empty_sc["found"] is True
    assert empty_sc["pages"] == []
    assert empty_sc["min_indexed_page"] == 1
    assert empty_sc["max_indexed_page"] == 3


def test_mcp_resources_list_templates_and_read():
    server = _rich_mcp_server()

    listed = server.handle_message({"jsonrpc": "2.0", "id": 40, "method": "resources/list"})
    assert listed is not None
    uris = [item["uri"] for item in listed["result"]["resources"]]
    assert "citelens://collections" in uris
    assert "citelens://documents/doc-algo" in uris

    templates = server.handle_message(
        {"jsonrpc": "2.0", "id": 41, "method": "resources/templates/list"}
    )
    assert templates is not None
    tpl_uris = [item["uriTemplate"] for item in templates["result"]["resourceTemplates"]]
    assert "citelens://documents/{document_id}" in tpl_uris
    assert "citelens://documents/{document_id}/page/{page}" in tpl_uris

    read_coll = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "resources/read",
            "params": {"uri": "citelens://collections"},
        }
    )
    assert read_coll is not None
    assert "cn-tech-docs" in read_coll["result"]["contents"][0]["text"]
    assert read_coll["result"]["contents"][0]["mimeType"] == "text/markdown"

    read_doc = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 43,
            "method": "resources/read",
            "params": {"uri": "citelens://documents/doc-algo"},
        }
    )
    assert read_doc is not None
    assert "Hello_Algo_TS.pdf" in read_doc["result"]["contents"][0]["text"]

    read_page = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 44,
            "method": "resources/read",
            "params": {"uri": "citelens://documents/doc-algo/page/2"},
        }
    )
    assert read_page is not None
    assert "TOMBSTONE" in read_page["result"]["contents"][0]["text"]

    not_found = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 45,
            "method": "resources/read",
            "params": {"uri": "citelens://documents/missing-doc"},
        }
    )
    assert not_found is not None and not_found["error"]["code"] == -32002

    bad_page = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 46,
            "method": "resources/read",
            "params": {"uri": "citelens://documents/doc-algo/page/0"},
        }
    )
    assert bad_page is not None and bad_page["error"]["code"] == -32602


def test_mcp_prompts_list_and_get():
    server = _rich_mcp_server()

    listed = server.handle_message({"jsonrpc": "2.0", "id": 50, "method": "prompts/list"})
    assert listed is not None
    names = [item["name"] for item in listed["result"]["prompts"]]
    assert names == ["grounded_qa_with_citations", "compare_documents"]

    qa_prompt = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 51,
            "method": "prompts/get",
            "params": {
                "name": "grounded_qa_with_citations",
                "arguments": {"question": "什么是懒删除？", "collection": "cn-tech-docs"},
            },
        }
    )
    assert qa_prompt is not None
    msg = qa_prompt["result"]["messages"][0]
    assert msg["role"] == "user"
    assert "什么是懒删除？" in msg["content"]["text"]
    assert "cn-tech-docs" in msg["content"]["text"]
    assert "get_chunk_context" in msg["content"]["text"]

    cmp_prompt = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 52,
            "method": "prompts/get",
            "params": {
                "name": "compare_documents",
                "arguments": {
                    "topic": "数据中心收入",
                    "doc_a": "NVIDIA_2022_10K.pdf",
                    "doc_b": "APPLE_2022_10K.pdf",
                },
            },
        }
    )
    assert cmp_prompt is not None
    cmp_text = cmp_prompt["result"]["messages"][0]["content"]["text"]
    assert "NVIDIA_2022_10K.pdf" in cmp_text
    assert "APPLE_2022_10K.pdf" in cmp_text

    missing_arg = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 53,
            "method": "prompts/get",
            "params": {"name": "grounded_qa_with_citations", "arguments": {}},
        }
    )
    assert missing_arg is not None and missing_arg["error"]["code"] == -32602

    unknown_prompt = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 54,
            "method": "prompts/get",
            "params": {"name": "does_not_exist", "arguments": {}},
        }
    )
    assert unknown_prompt is not None and unknown_prompt["error"]["code"] == -32602


def _rich_mcp_server() -> McpServer:
    docs = [
        {
            "document_id": "doc-algo",
            "source_path": "data/uploads/cn-tech-docs/Hello_Algo_TS.pdf",
            "collection": "cn-tech-docs",
            "chunk_count": 4,
            "chunk_ids": ["doc-algo:0", "doc-algo:1", "doc-algo:2", "doc-algo:3"],
        }
    ]
    details = {
        "doc-algo": {
            "manifest": {
                "document_id": "doc-algo",
                "source_path": "data/uploads/cn-tech-docs/Hello_Algo_TS.pdf",
                "collection": "cn-tech-docs",
            },
            "chunks": [
                {
                    "chunk_id": "doc-algo:0",
                    "text": "第1页：哈希表基础与数组桶位映射。",
                    "metadata": {"page": 1, "pages": [1], "page_count": 359, "parser": "pymupdf"},
                },
                {
                    "chunk_id": "doc-algo:1",
                    "text": (
                        "<!-- page: 2 -->开放寻址哈希表不能直接删除元素，需要使用 TOMBSTONE 标记。"
                    ),
                    "metadata": {"page": 2, "pages": [2], "page_count": 359, "parser": "pymupdf"},
                },
                {
                    "chunk_id": "doc-algo:2",
                    "text": "跨页段落：懒删除在探测时继续向后查找，插入时可复用标记槽位。",
                    "metadata": {
                        "page": 2,
                        "pages": [2, 3],
                        "page_count": 359,
                        "parser": "pymupdf",
                    },
                },
                {
                    "chunk_id": "doc-algo:3",
                    "text": "第3页：负载因子过高时需要扩容并重新哈希。",
                    "metadata": {"page": 3, "pages": [3], "page_count": 359, "parser": "pymupdf"},
                },
            ],
        }
    }
    return McpServer(
        lambda: FakePipeline(_answerable_response()),
        list_documents_fn=lambda coll: [d for d in docs if coll is None or d["collection"] == coll],
        get_document_fn=lambda doc_id: details.get(doc_id),
    )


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
