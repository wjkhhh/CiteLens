# 功能：验证阶段 F MVP 从摄取到查询、MCP tool 和评估的端到端闭环。
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_mvp_ingest_query_mcp_and_evaluate_flow(tmp_path):
    data_dir = tmp_path / "data"
    log_dir = tmp_path / "logs"
    settings_path = _write_settings(tmp_path)
    pdf_path = tmp_path / "phase-f-guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n% phase f fixture\n")

    ingestion_result = _ingest_fixture_pdf(
        pdf_path=pdf_path,
        data_dir=data_dir,
        log_dir=log_dir,
        collection="manuals",
    )
    assert ingestion_result.chunk_ids

    env = _subprocess_env(
        data_dir=data_dir,
        log_dir=log_dir,
        settings_path=settings_path,
    )
    query_payload = _run_json_command(
        [
            sys.executable,
            "scripts/query.py",
            "--query",
            "phasef orbital mango knowledge hub",
            "--collection",
            "manuals",
            "--top-k",
            "3",
        ],
        env=env,
    )

    assert query_payload["answerable"] is True
    assert query_payload["citations"][0]["source"] == str(pdf_path)

    mcp_payload = _run_mcp_tool_call(env=env)
    tool_result = mcp_payload["result"]
    assert tool_result["isError"] is False
    assert "phase-f-guide.pdf" in tool_result["content"][0]["text"]
    assert tool_result["structuredContent"]["citations"][0]["source"] == str(pdf_path)

    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "query": "phasef orbital mango knowledge hub",
                "expected_chunk_ids": [ingestion_result.chunk_ids[0]],
                "expected_sources": [str(pdf_path)],
                "expected_answerable": True,
                "collection": "manuals",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    evaluation_payload = _run_json_command(
        [sys.executable, "scripts/evaluate.py", "--golden", str(golden_path), "--top-k", "3"],
        env=env,
    )

    assert evaluation_payload["case_count"] == 1
    assert evaluation_payload["averages"]["hit"] == 1.0
    assert evaluation_payload["averages"]["source_coverage"] == 1.0
    assert evaluation_payload["averages"]["no_answer_correct"] == 1.0
    assert (log_dir / "ingestion_trace.jsonl").exists()
    assert (log_dir / "query_trace.jsonl").exists()


def _ingest_fixture_pdf(
    *,
    pdf_path: Path,
    data_dir: Path,
    log_dir: Path,
    collection: str,
):
    loader = PdfLoader(
        converter=lambda _: (
            "PhaseF orbital mango knowledge hub guide.\n"
            "The local MCP server returns citations for query_knowledge_hub.\n"
            "\f"
            "Evaluation confirms hit, source coverage, and answerability."
        )
    )
    pipeline = IngestionPipeline(
        loader=loader,
        splitter=RecursiveSplitter(),
        embedding=HashEmbedding(dimension=128),
        vector_store=ChromaStore(data_dir / "db" / "chroma"),
        bm25=BM25Indexer(data_dir / "db" / "bm25"),
        integrity_store=SQLiteFileIntegrityStore(data_dir / "ingestion_history.sqlite3"),
        trace_logger=JsonlTraceLogger(log_dir / "ingestion_trace.jsonl"),
    )
    return pipeline.run(pdf_path, collection=collection)


def _write_settings(tmp_path: Path) -> Path:
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "\n".join(
            [
                "retrieval:",
                "  top_k: 3",
                "no_answer:",
                "  min_score: 0.0",
                "  min_sources: 1",
                "  citation_required: true",
            ]
        ),
        encoding="utf-8",
    )
    return settings_path


def _subprocess_env(*, data_dir: Path, log_dir: Path, settings_path: Path) -> dict[str, str]:
    pythonpath = str(Path.cwd() / "src")
    if os.environ.get("PYTHONPATH"):
        pythonpath = pythonpath + os.pathsep + os.environ["PYTHONPATH"]
    return {
        **os.environ,
        "AGENT_MINI_DATA_DIR": str(data_dir),
        "AGENT_MINI_LOG_DIR": str(log_dir),
        "AGENT_MINI_SETTINGS": str(settings_path),
        "PYTHONPATH": pythonpath,
    }


def _run_json_command(command: list[str], *, env: dict[str, str]) -> dict[str, object]:
    result = subprocess.run(
        command,
        capture_output=True,
        check=False,
        text=True,
        env=env,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _run_mcp_tool_call(*, env: dict[str, str]) -> dict[str, object]:
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {
                    "query": "phasef orbital mango knowledge hub",
                    "collection": "manuals",
                    "top_k": 3,
                },
            },
        },
    ]
    result = subprocess.run(
        [sys.executable, "scripts/mcp_server.py"],
        input="\n".join(json.dumps(request) for request in requests) + "\n",
        capture_output=True,
        check=False,
        text=True,
        env=env,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert responses[0]["result"]["protocolVersion"]
    return responses[1]
