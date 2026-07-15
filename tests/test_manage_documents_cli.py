# 功能：验证 DocumentManager 命令行入口可以检查和删除本地文档索引。
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.chroma import ChromaStore


def _settings_file(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "\n".join(
            [
                "paths:",
                f"  data_dir: '{data_dir.as_posix()}'",
                f"  log_dir: '{(tmp_path / 'logs').as_posix()}'",
                "collections:",
                "  default: manuals",
                "providers:",
                "  embedding: hash",
                "  embedding_dimension: 3",
                "  vector_store: local_chroma",
                "  sparse_store: bm25",
            ]
        ),
        encoding="utf-8",
    )
    return settings_path


def _record(chunk_id: str, source: str) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        text=f"{chunk_id} alpha handbook",
        metadata={"source": source, "source_path": source, "collection": "manuals"},
        embedding=[0.1, 0.2, 0.3],
        embedding_dim=3,
        embedding_model="test",
    )


def _seed_document(tmp_path: Path, source: str) -> None:
    data_dir = tmp_path / "data"
    Path(source).write_text("alpha handbook", encoding="utf-8")
    records = [_record("chunk-1", source), _record("chunk-2", source)]
    ChromaStore(data_dir / "db" / "chroma").upsert(records)
    BM25Indexer(data_dir / "db" / "bm25").upsert(records)
    SQLiteFileIntegrityStore(data_dir / "ingestion_history.sqlite3").mark_success(
        source, file_hash="abc123", chunk_count=2
    )
    JsonIndexManifestStore(data_dir / "db" / "manifests" / "index.json").upsert(
        IndexManifest(
            document_id="doc-1",
            collection="manuals",
            source_path=source,
            content_hash="abc123",
            chunk_ids=["chunk-1", "chunk-2"],
            vector_store_ids=["chunk-1", "chunk-2"],
            bm25_doc_ids=["chunk-1", "chunk-2"],
        )
    )


def test_manage_documents_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "scripts/manage_documents.py", "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "reconcile" in result.stdout
    assert "delete-by-source" in result.stdout


def test_manage_documents_cli_reconcile_outputs_json_report(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)

    result = subprocess.run(
        [
            sys.executable,
            "scripts/manage_documents.py",
            "--settings",
            str(settings_path),
            "reconcile",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload == {
        "manifest_count": 1,
        "missing_vector_ids": {},
        "missing_bm25_ids": {},
        "duplicate_source_manifests": [],
        "consistent": True,
    }


def test_manage_documents_cli_delete_by_source_removes_all_local_indexes(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)

    result = subprocess.run(
        [
            sys.executable,
            "scripts/manage_documents.py",
            "--settings",
            str(settings_path),
            "delete-by-source",
            "--source",
            source,
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["found"] is True
    assert payload["document_id"] == "doc-1"
    assert payload["vector_deleted"] == 2
    assert payload["bm25_deleted"] == 2
    assert payload["history_deleted"] is True
    assert payload["manifest_deleted"] is True

    data_dir = tmp_path / "data"
    assert ChromaStore(data_dir / "db" / "chroma").get_by_ids(["chunk-1", "chunk-2"]) == []
    assert BM25Indexer(data_dir / "db" / "bm25").get_by_ids(["chunk-1", "chunk-2"]) == []
    assert (
        JsonIndexManifestStore(data_dir / "db" / "manifests" / "index.json").get_by_document_id(
            "doc-1"
        )
        is None
    )
    assert (
        SQLiteFileIntegrityStore(data_dir / "ingestion_history.sqlite3").get_record("abc123")
        is None
    )
