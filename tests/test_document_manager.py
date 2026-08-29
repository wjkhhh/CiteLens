# 功能：验证 DocumentManager 能基于 IndexManifest 删除和检查跨存储索引一致性。
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord, Document, IndexManifest, RetrievalResult
from agent_mini.ingestion.document_manager import DocumentManager, DocumentManagerError
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.providers import create_document_manager


def _record(chunk_id: str, source: str = "guide.pdf") -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        text=f"{chunk_id} alpha handbook",
        metadata={"source": source, "source_path": source, "collection": "manuals"},
        embedding=[0.1, 0.2, 0.3],
        embedding_dim=3,
        embedding_model="test",
    )


class _MemoryVectorStore(BaseVectorStore):
    def __init__(self) -> None:
        self.records: dict[str, ChunkRecord] = {}

    def upsert(self, records: list[ChunkRecord]) -> int:
        for record in records:
            self.records[record.chunk_id] = record
        return len(records)

    def query(
        self,
        vector: list[float],
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        return []

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        return [self.records[chunk_id] for chunk_id in ids if chunk_id in self.records]

    def delete_by_ids(self, ids: list[str]) -> int:
        deleted = 0
        for chunk_id in ids:
            if chunk_id in self.records:
                del self.records[chunk_id]
                deleted += 1
        return deleted

    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        matching_ids = [
            chunk_id
            for chunk_id, record in self.records.items()
            if all(record.metadata.get(key) == value for key, value in filters.items())
        ]
        return self.delete_by_ids(matching_ids)


class _FailingGetVectorStore(_MemoryVectorStore):
    def __init__(self) -> None:
        super().__init__()
        self.fail_on_get = False

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        if self.fail_on_get:
            raise RuntimeError("SECRET_RESPONSE_BODY from vector provider")
        return super().get_by_ids(ids)


@dataclass
class _PipelineCall:
    source_path: str
    collection: str
    force: bool


class _RebuildPipeline:
    def __init__(
        self,
        *,
        error_for: set[str] | None = None,
        on_success: Callable[[str], None] | None = None,
    ) -> None:
        self.calls: list[_PipelineCall] = []
        self.error_for = error_for or set()
        self.on_success = on_success

    def run(self, source_path: str, *, collection: str, force: bool):
        self.calls.append(
            _PipelineCall(
                source_path=source_path,
                collection=collection,
                force=force,
            )
        )
        if source_path in self.error_for:
            raise RuntimeError(f"cannot rebuild {source_path}")
        if self.on_success is not None:
            self.on_success(source_path)
        return type(
            "RebuildResult",
            (),
            {
                "content_hash": f"rebuilt-{source_path}",
                "document": Document(
                    id=f"document:{source_path}",
                    source=source_path,
                    text="rebuilt",
                ),
            },
        )()


def _manifest(
    document_id: str,
    source_path: str,
    *,
    vector_ids: list[str] | None = None,
    bm25_ids: list[str] | None = None,
) -> IndexManifest:
    chunk_ids = vector_ids or bm25_ids or [f"{document_id}-chunk"]
    return IndexManifest(
        document_id=document_id,
        collection="manuals",
        source_path=source_path,
        content_hash=f"hash-{document_id}",
        chunk_ids=chunk_ids,
        vector_store_ids=vector_ids or chunk_ids,
        bm25_doc_ids=bm25_ids or chunk_ids,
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


def test_document_manager_reconcile_reports_duplicate_source_manifests(tmp_path):
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    source = str(tmp_path / "guide.pdf")
    manifests = [_manifest("doc-b", source), _manifest("doc-a", source)]
    for manifest in manifests:
        records = [_record(chunk_id, source) for chunk_id in manifest.chunk_ids]
        vector_store.upsert(records)
        bm25.upsert(records)
        manifest_store.upsert(manifest)
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )

    report = manager.reconcile()

    assert report.missing_vector_ids == {}
    assert report.missing_bm25_ids == {}
    assert len(report.duplicate_source_manifests) == 1
    duplicate_group = report.duplicate_source_manifests[0]
    assert duplicate_group.source_path == source
    assert duplicate_group.collection == "manuals"
    assert duplicate_group.document_ids == ["doc-a", "doc-b"]


def test_document_manager_reconcile_hides_provider_error_message(tmp_path):
    source = str(tmp_path / "guide.pdf")
    vector_store = _FailingGetVectorStore()
    vector_store.fail_on_get = True
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest_store.upsert(_manifest("doc-1", source, vector_ids=["chunk-1"]))
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=BM25Indexer(tmp_path / "bm25"),
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        manifest_store=manifest_store,
    )

    with pytest.raises(DocumentManagerError) as caught:
        manager.reconcile()

    assert str(caught.value) == "Document reconciliation failed: RuntimeError"
    assert "SECRET_RESPONSE_BODY" not in str(caught.value)
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert "SECRET_RESPONSE_BODY" in str(caught.value.__cause__)


def test_document_manager_repair_hides_after_reconcile_provider_error(tmp_path):
    source_path = tmp_path / "guide.pdf"
    source_path.write_text("alpha handbook", encoding="utf-8")
    source = str(source_path)
    vector_store = _FailingGetVectorStore()
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest_store.upsert(_manifest("doc-1", source, vector_ids=["missing"], bm25_ids=["missing"]))
    pipeline = _RebuildPipeline(on_success=lambda _: setattr(vector_store, "fail_on_get", True))
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=BM25Indexer(tmp_path / "bm25"),
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        manifest_store=manifest_store,
        ingestion_pipeline=pipeline,
    )

    with pytest.raises(DocumentManagerError) as caught:
        manager.repair()

    assert str(caught.value) == "Document reconciliation failed: RuntimeError"
    assert "SECRET_RESPONSE_BODY" not in str(caught.value)
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert "SECRET_RESPONSE_BODY" in str(caught.value.__cause__)


def test_document_manager_rebuild_returns_not_indexed_without_running_pipeline(tmp_path):
    pipeline = _RebuildPipeline()
    manager = DocumentManager(
        vector_store=ChromaStore(tmp_path / "chroma"),
        bm25=BM25Indexer(tmp_path / "bm25"),
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        manifest_store=JsonIndexManifestStore(tmp_path / "manifests.json"),
        ingestion_pipeline=pipeline,
    )

    result = manager.rebuild_by_source("unknown.pdf", collection="manuals")

    assert result.status == "not_indexed"
    assert pipeline.calls == []


def test_document_manager_rebuild_returns_source_missing_without_changing_stores(tmp_path):
    source_path = tmp_path / "missing.pdf"
    source_path.write_text("alpha handbook", encoding="utf-8")
    source = str(source_path)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest = _manifest("doc-1", source)
    records = [_record(chunk_id, source) for chunk_id in manifest.chunk_ids]
    vector_store.upsert(records)
    bm25.upsert(records)
    integrity_store.mark_success(source, file_hash=manifest.content_hash, chunk_count=1)
    manifest_store.upsert(manifest)
    source_path.unlink()
    pipeline = _RebuildPipeline()
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        ingestion_pipeline=pipeline,
    )
    before = (
        vector_store.get_by_ids(manifest.vector_store_ids),
        bm25.get_by_ids(manifest.bm25_doc_ids),
        integrity_store.get_record(manifest.content_hash),
        manifest_store.list_all(),
    )

    result = manager.rebuild_by_source(source, collection="manuals")

    after = (
        vector_store.get_by_ids(manifest.vector_store_ids),
        bm25.get_by_ids(manifest.bm25_doc_ids),
        integrity_store.get_record(manifest.content_hash),
        manifest_store.list_all(),
    )
    assert result.status == "source_missing"
    assert pipeline.calls == []
    assert after == before


def test_document_manager_rebuild_repairs_drift_with_real_pipeline(tmp_path):
    source_path = tmp_path / "guide.pdf"
    source_path.write_bytes(b"%PDF-1.4 deterministic")
    source = str(source_path)
    vector_store = _MemoryVectorStore()
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "Alpha beta handbook"),
        splitter=RecursiveSplitter(chunk_size=24, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )
    first = pipeline.run(source_path, collection="manuals")
    assert first.chunk_ids is not None

    vector_store.delete_by_ids(first.chunk_ids)
    bm25.delete_by_ids(first.chunk_ids)
    manifest_store.upsert(
        IndexManifest(
            document_id=first.content_hash,
            collection="manuals",
            source_path=source,
            content_hash=first.content_hash,
            chunk_ids=["stale"],
            vector_store_ids=["stale"],
            bm25_doc_ids=["stale"],
        )
    )
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        ingestion_pipeline=pipeline,
    )

    result = manager.rebuild_by_source(source, collection="manuals")

    manifest = manifest_store.get_by_source(source, "manuals")
    history = integrity_store.get_record(first.content_hash)
    assert result.status == "rebuilt"
    assert result.document_id == first.content_hash
    assert [
        record.chunk_id for record in vector_store.get_by_ids(first.chunk_ids)
    ] == first.chunk_ids
    assert [record.chunk_id for record in bm25.get_by_ids(first.chunk_ids)] == first.chunk_ids
    assert manifest is not None
    assert manifest.chunk_ids == first.chunk_ids
    assert manifest.vector_store_ids == first.chunk_ids
    assert manifest.bm25_doc_ids == first.chunk_ids
    assert history is not None
    assert history.status == "success"
    assert history.chunk_count == len(first.chunk_ids)
    assert manager.reconcile().missing_vector_ids == {}
    assert manager.reconcile().missing_bm25_ids == {}


def test_document_manager_repair_rebuilds_all_drifted_sources_best_effort(tmp_path):
    source_a_path = tmp_path / "a.pdf"
    source_b_path = tmp_path / "b.pdf"
    source_a_path.write_text("alpha", encoding="utf-8")
    source_b_path.write_text("beta", encoding="utf-8")
    source_a = str(source_a_path)
    source_b = str(source_b_path)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest_a = _manifest("doc-a", source_a, vector_ids=["a-missing"])
    manifest_b = _manifest("doc-b", source_b, vector_ids=["b-missing"])
    bm25.upsert(
        [
            _record("a-missing", source_a),
            _record("b-missing", source_b),
        ]
    )
    manifest_store.upsert(manifest_a)
    manifest_store.upsert(manifest_b)

    def restore_successful_source(source_path: str) -> None:
        if source_path == source_a:
            vector_store.upsert([_record("a-missing", source_a)])

    pipeline = _RebuildPipeline(
        error_for={source_b},
        on_success=restore_successful_source,
    )
    manager = DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        ingestion_pipeline=pipeline,
    )

    report = manager.repair()

    assert [(call.source_path, call.force) for call in pipeline.calls] == [
        (source_a, True),
        (source_b, True),
    ]
    assert [result.status for result in report.results] == ["rebuilt", "failed"]
    assert report.after.missing_vector_ids == {"doc-b": ["b-missing"]}


def test_document_manager_factory_uses_pdf_loader_factory(tmp_path, monkeypatch):
    expected_loader = PdfLoader(converter=lambda _: "factory loader")
    monkeypatch.setattr(
        "agent_mini.providers.factory.create_pdf_loader",
        lambda _settings: expected_loader,
    )

    manager = create_document_manager(Settings(data_dir=tmp_path))

    assert manager.ingestion_pipeline.loader is expected_loader
