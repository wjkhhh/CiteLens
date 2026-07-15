# 功能：验证 DocumentManager 命令行入口的检查、删除、重建和修复行为。
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.document_manager import DocumentManagerError
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.chroma import ChromaStore
from scripts import manage_documents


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


def _seeded_storage_state(tmp_path: Path) -> dict[str, object]:
    data_dir = tmp_path / "data"
    chunk_ids = ["chunk-1", "chunk-2"]
    return {
        "vector": ChromaStore(data_dir / "db" / "chroma").get_by_ids(chunk_ids),
        "bm25": BM25Indexer(data_dir / "db" / "bm25").get_by_ids(chunk_ids),
        "manifest": JsonIndexManifestStore(data_dir / "db" / "manifests" / "index.json").list_all(),
        "history": SQLiteFileIntegrityStore(data_dir / "ingestion_history.sqlite3").get_record(
            "abc123"
        ),
    }


def _run_cli(
    arguments: list[str], *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    process_env = os.environ.copy()
    if env is not None:
        process_env.update(env)
    return subprocess.run(
        [sys.executable, "scripts/manage_documents.py", *arguments],
        capture_output=True,
        check=False,
        text=True,
        env=process_env,
    )


def _fake_markitdown_env(tmp_path: Path) -> dict[str, str]:
    module_dir = tmp_path / "fake_modules"
    module_dir.mkdir()
    (module_dir / "markitdown.py").write_text(
        "# 功能：为 CLI 测试提供确定性 PDF 文本转换。\n"
        "class MarkItDown:\n"
        "    def convert(self, path):\n"
        "        return type('Conversion', (), {'text_content': 'alpha handbook'})()\n",
        encoding="utf-8",
    )
    paths = [str(module_dir)]
    if current_path := os.environ.get("PYTHONPATH"):
        paths.append(current_path)
    return {"PYTHONPATH": os.pathsep.join(paths)}


class _FailingReconcileManager:
    def reconcile(self):
        _raise_safe_reconcile_error()

    def repair(self):
        _raise_safe_reconcile_error()


def _raise_safe_reconcile_error() -> None:
    try:
        raise RuntimeError("SECRET_RESPONSE_BODY from provider")
    except RuntimeError as exc:
        raise DocumentManagerError("Document reconciliation failed: RuntimeError") from exc


@pytest.mark.parametrize("command", [["reconcile"], ["reconcile", "--repair"]])
def test_manage_documents_cli_hides_reconcile_provider_error(
    monkeypatch, capsys, tmp_path, command
):
    settings_path = _settings_file(tmp_path)
    monkeypatch.setattr(
        manage_documents,
        "create_document_manager",
        lambda settings: _FailingReconcileManager(),
    )

    result = manage_documents.main(["--settings", str(settings_path), *command])
    captured = capsys.readouterr()

    assert result == 1
    assert captured.out == ""
    assert captured.err.strip() == "Document reconciliation failed: RuntimeError"
    assert "SECRET_RESPONSE_BODY" not in captured.out
    assert "SECRET_RESPONSE_BODY" not in captured.err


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
    assert "rebuild-by-source" in result.stdout

    reconcile_help = _run_cli(["reconcile", "--help"])

    assert reconcile_help.returncode == 0
    assert "--repair" in reconcile_help.stdout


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


def test_manage_documents_cli_rebuild_reports_not_indexed_and_source_missing(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")

    not_indexed = _run_cli(
        ["--settings", str(settings_path), "rebuild-by-source", "--source", source]
    )

    assert not_indexed.returncode == 0
    assert json.loads(not_indexed.stdout) == {
        "source_path": source,
        "collection": "manuals",
        "status": "not_indexed",
        "document_id": None,
        "error": None,
    }

    _seed_document(tmp_path, source)
    Path(source).unlink()
    before = _seeded_storage_state(tmp_path)
    source_missing = _run_cli(
        ["--settings", str(settings_path), "rebuild-by-source", "--source", source]
    )
    after = _seeded_storage_state(tmp_path)

    assert source_missing.returncode == 0
    assert after["vector"] == before["vector"]
    assert after["bm25"] == before["bm25"]
    assert after["manifest"] == before["manifest"]
    assert after["history"] == before["history"]
    assert json.loads(source_missing.stdout) == {
        "source_path": source,
        "collection": "manuals",
        "status": "source_missing",
        "document_id": "doc-1",
        "error": None,
    }


def test_manage_documents_cli_rebuild_reindexes_a_source(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)

    result = _run_cli(
        ["--settings", str(settings_path), "rebuild-by-source", "--source", source],
        env=_fake_markitdown_env(tmp_path),
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["source_path"] == source
    assert payload["collection"] == "manuals"
    assert payload["status"] == "rebuilt"
    assert payload["document_id"] is not None
    assert payload["error"] is None


def test_manage_documents_cli_reconcile_fail_on_drift_includes_duplicate_sources(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)
    data_dir = tmp_path / "data"
    ChromaStore(data_dir / "db" / "chroma").delete_by_ids(["chunk-1"])
    JsonIndexManifestStore(data_dir / "db" / "manifests" / "index.json").upsert(
        IndexManifest(
            document_id="doc-2",
            collection="manuals",
            source_path=source,
            content_hash="def456",
            chunk_ids=["chunk-3"],
            vector_store_ids=["chunk-3"],
            bm25_doc_ids=["chunk-3"],
        )
    )

    result = _run_cli(["--settings", str(settings_path), "reconcile", "--fail-on-drift"])

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["consistent"] is False
    assert payload["missing_vector_ids"] == {"doc-1": ["chunk-1"], "doc-2": ["chunk-3"]}
    assert payload["missing_bm25_ids"] == {"doc-2": ["chunk-3"]}
    assert payload["duplicate_source_manifests"] == [
        {
            "source_path": source,
            "collection": "manuals",
            "document_ids": ["doc-1", "doc-2"],
        }
    ]


def test_manage_documents_cli_duplicate_only_drift_returns_two(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)
    data_dir = tmp_path / "data"
    JsonIndexManifestStore(data_dir / "db" / "manifests" / "index.json").upsert(
        IndexManifest(
            document_id="doc-2",
            collection="manuals",
            source_path=source,
            content_hash="def456",
            chunk_ids=["chunk-2"],
            vector_store_ids=["chunk-2"],
            bm25_doc_ids=["chunk-2"],
        )
    )

    result = _run_cli(["--settings", str(settings_path), "reconcile", "--fail-on-drift"])

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["missing_vector_ids"] == {}
    assert payload["missing_bm25_ids"] == {}
    assert payload["duplicate_source_manifests"] == [
        {
            "source_path": source,
            "collection": "manuals",
            "document_ids": ["doc-1", "doc-2"],
        }
    ]


def test_manage_documents_cli_reconcile_repair_returns_after_report(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)
    data_dir = tmp_path / "data"
    ChromaStore(data_dir / "db" / "chroma").delete_by_ids(["chunk-1"])

    result = _run_cli(
        ["--settings", str(settings_path), "reconcile", "--repair"],
        env=_fake_markitdown_env(tmp_path),
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["before"]["missing_vector_ids"] == {"doc-1": ["chunk-1"]}
    assert payload["after"]["missing_vector_ids"] == {}
    assert payload["after"]["missing_bm25_ids"] == {}
    assert payload["results"]
    assert all(item["status"] == "rebuilt" for item in payload["results"])


def test_manage_documents_cli_reconcile_repair_returns_two_when_drift_remains(tmp_path):
    settings_path = _settings_file(tmp_path)
    source = str(tmp_path / "guide.pdf")
    _seed_document(tmp_path, source)
    data_dir = tmp_path / "data"
    ChromaStore(data_dir / "db" / "chroma").delete_by_ids(["chunk-1"])
    Path(source).unlink()

    result = _run_cli(["--settings", str(settings_path), "reconcile", "--repair"])

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["after"]["missing_vector_ids"] == {"doc-1": ["chunk-1"]}
    assert payload["results"] == [
        {
            "source_path": source,
            "collection": "manuals",
            "status": "source_missing",
            "document_id": "doc-1",
            "error": None,
        }
    ]
