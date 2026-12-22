# 功能：以子进程验证阶段 E MCP stdio 入口只在 stdout 输出 JSON-RPC 响应。
from __future__ import annotations

import json
import os
import subprocess
import sys

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_mcp_stdio_initialize_list_and_call_use_json_rpc_stdout(tmp_path):
    data_dir = tmp_path / "data"
    log_dir = tmp_path / "logs"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "\n".join(
            [
                "no_answer:",
                "  min_score: 0.0",
                "  min_sources: 1",
                "  citation_required: true",
            ]
        ),
        encoding="utf-8",
    )
    _seed_indexes(data_dir)
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        },
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {"query": "alpha retrieval", "top_k": 1, "collection": "manuals"},
            },
        },
        {"jsonrpc": "2.0", "id": 6, "method": "resources/list"},
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "resources/read",
            "params": {"uri": "citelens://collections"},
        },
        {"jsonrpc": "2.0", "id": 8, "method": "prompts/list"},
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "prompts/get",
            "params": {
                "name": "grounded_qa_with_citations",
                "arguments": {"question": "What is alpha retrieval?"},
            },
        },
    ]
    env = {
        **os.environ,
        "AGENT_MINI_SETTINGS": str(settings_path),
        "AGENT_MINI_DATA_DIR": str(data_dir),
        "AGENT_MINI_LOG_DIR": str(log_dir),
    }

    protocol_error_lines = [
        "{not-json",
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "query_knowledge_hub", "arguments": []},
            }
        ),
    ]
    result = subprocess.run(
        [sys.executable, "scripts/mcp_server.py"],
        input="\n".join([*(json.dumps(request) for request in requests), *protocol_error_lines])
        + "\n",
        capture_output=True,
        check=False,
        text=True,
        env=env,
        timeout=10,
    )

    assert result.returncode == 0
    assert result.stderr == ""
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert [response["id"] for response in responses] == [1, 2, 3, 6, 7, 8, 9, None, 4, 5]
    assert responses[0]["result"]["capabilities"] == {
        "tools": {},
        "resources": {},
        "prompts": {},
    }
    assert [tool["name"] for tool in responses[1]["result"]["tools"]] == [
        "query_knowledge_hub",
        "list_collections",
        "get_document_summary",
        "get_chunk_context",
        "get_document_pages",
    ]
    tool_result = responses[2]["result"]
    assert tool_result["isError"] is False
    assert "alpha.pdf" in tool_result["content"][0]["text"]
    assert tool_result["structuredContent"]["citations"][0]["source"] == "alpha.pdf"
    assert responses[3]["result"]["resources"][0]["uri"] == "citelens://collections"
    assert "Indexed Collections" in responses[4]["result"]["contents"][0]["text"]
    assert len(responses[5]["result"]["prompts"]) == 2
    assert "What is alpha retrieval?" in responses[6]["result"]["messages"][0]["content"]["text"]
    assert [response["error"]["code"] for response in responses[7:]] == [
        -32700,
        -32601,
        -32602,
    ]
    assert responses[9]["error"]["message"] == "Tool arguments must be an object."


def _seed_indexes(data_dir):
    embedding = HashEmbedding(dimension=128)
    vector_store = ChromaStore(data_dir / "db" / "chroma")
    bm25 = BM25Indexer(data_dir / "db" / "bm25")
    text = "Alpha retrieval handbook explains the local MCP knowledge hub."
    vector = embedding.embed_texts([text])[0]
    records = [
        ChunkRecord(
            chunk_id="chunk-alpha",
            text=text,
            metadata={"source": "alpha.pdf", "page": "1", "collection": "manuals"},
            embedding=vector,
            embedding_model=embedding.model_name,
            embedding_dim=128,
        )
    ]
    vector_store.upsert(records)
    bm25.upsert(records)
