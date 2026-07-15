# 功能：验证 DocumentManager 能基于 IndexManifest 删除和检查跨存储索引一致性。
from __future__ import annotations

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.document_manager import DocumentManager
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.chroma import ChromaStore


def _record(chunk_id: str, source: str = "guide.pdf") -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        text=f"{chunk_id} alpha handbook",
        metadata={"source": source, "source_path": source, "collection": "manuals"},
        embedding=[0.1, 0.2, 0.3],
        embedding_dim=3,
        embedding_model="test",
    )


def test_bm25_can_fetch_and_delete_by_chunk_ids(tmp_path):
    bm25 = BM25Indexer(tmp_path / "bm25")
    bm25.upsert([_record("chunk-1"), _record("chunk-2")])

    assert [record.chunk_id for record in bm25.get_by_ids(["chunk-1", "missing"])] == ["chunk-1"]
    assert bm25.delete_by_ids(["chunk-1", "missing"]) == 1
    assert bm25.get_by_ids(["chunk-1"]) == []
    assert bm25.count() == 1


def test_chroma_can_delete_exact_chunk_ids(tmp_path):
    store = ChromaStore(tmp_path / "chroma")
    store.upsert([_record("chunk-1"), _record("chunk-2")])

    assert store.delete_by_ids(["chunk-1", "missing"]) == 1
    assert store.get_by_ids(["chunk-1"]) == []
    assert [record.chunk_id for record in store.get_by_ids(["chunk-2"])] == ["chunk-2"]


def test_document_manager_deletes_document_across_stores(tmp_path):
    source = str(tmp_path / "guide.pdf")
    (tmp_path / "guide.pdf").write_text("alpha handbook", encoding="utf-8")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    records = [_record("chunk-1", source), _record("chunk-2", source)]
    vector_store.upsert(records)
    bm25.upsert(records)
    integrity_store.mark_success(source, file_hash="abc123", chunk_count=2)
    manifest_store.upsert(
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
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )

    result = manager.delete_by_source(source, collection="manuals")

    assert result.found is True
    assert result.vector_deleted == 2
    assert result.bm25_deleted == 2
    assert result.history_deleted is True
    assert result.manifest_deleted is True
    assert vector_store.get_by_ids(["chunk-1", "chunk-2"]) == []
    assert bm25.get_by_ids(["chunk-1", "chunk-2"]) == []
    assert integrity_store.get_record("abc123") is None
    assert manifest_store.get_by_document_id("doc-1") is None


def test_document_manager_reconcile_reports_missing_ids(tmp_path):
    source = "guide.pdf"
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    vector_store.upsert([_record("chunk-1", source)])
    bm25.upsert([_record("chunk-2", source)])
    manifest_store.upsert(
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
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )

    report = manager.reconcile()

    assert report.manifest_count == 1
    assert report.missing_vector_ids == {"doc-1": ["chunk-2"]}
    assert report.missing_bm25_ids == {"doc-1": ["chunk-1"]}
