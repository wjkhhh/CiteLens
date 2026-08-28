# 功能：验证阶段 D evaluate 命令能读取 golden JSONL 并输出轻量检索指标。
from __future__ import annotations

import json
import subprocess
import sys

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_evaluate_cli_runs_against_golden_jsonl(tmp_path):
    data_dir = tmp_path / "data"
    embedding = HashEmbedding(dimension=128)
    vector_store = ChromaStore(data_dir / "db" / "chroma")
    bm25 = BM25Indexer(data_dir / "db" / "bm25")
    text = "Alpha handbook explains retrieval evaluation."
    record = ChunkRecord(
        chunk_id="chunk-alpha",
        text=text,
        metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
        embedding=embedding.embed_texts([text])[0],
        embedding_model=embedding.model_name,
        embedding_dim=128,
    )
    vector_store.upsert([record])
    bm25.upsert([record])

    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"paths:\n  data_dir: {data_dir.as_posix()}\nno_answer:\n  min_score: 0.0\n",
        encoding="utf-8",
    )
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "query": "alpha evaluation",
                "expected_chunk_ids": ["chunk-alpha"],
                "expected_sources": ["guide.pdf"],
                "expected_answerable": True,
                "collection": "manuals",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--settings",
            str(settings_path),
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["case_count"] == 1
    assert payload["averages"]["hit"] == 1.0
    assert payload["averages"]["mrr"] == 1.0
    assert payload["averages"]["no_answer_correct"] == 1.0
    assert "quality" not in payload


def test_evaluate_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "scripts/evaluate.py", "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "--golden" in result.stdout
    assert "--quality-provider" in result.stdout


def test_evaluate_cli_unavailable_quality_provider_degrades_to_skip(tmp_path):
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps({"query": "missing topic", "expected_answerable": False}) + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--quality-provider",
            "ragas",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["case_count"] == 1
    assert payload["quality"]["provider"] == "ragas"
    assert payload["quality"]["status"] == "skip"
    assert "reason" in payload["quality"]


def test_evaluate_cli_rejects_unknown_quality_provider(tmp_path):
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text("", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--quality-provider",
            "unknown",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode != 0
