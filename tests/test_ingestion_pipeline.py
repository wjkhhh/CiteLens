# 功能：验证阶段 C 摄取管线能完成切分、编码、索引、追踪和重复摄取跳过。
from __future__ import annotations

import json

import pytest

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore, compute_file_sha256
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_pipeline_ingests_pdf_into_dense_and_bm25_indexes_with_trace(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    loader = PdfLoader(converter=lambda _: "Alpha beta handbook\n\fGamma delta appendix")
    splitter = RecursiveSplitter(chunk_size=24, chunk_overlap=0)
    embedding = HashEmbedding(dimension=8)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    trace_logger = JsonlTraceLogger(tmp_path / "traces.jsonl")
    pipeline = IngestionPipeline(
        loader=loader,
        splitter=splitter,
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=trace_logger,
    )

    result = pipeline.run(pdf_path, collection="manuals")

    assert not result.skipped
    assert result.document is not None
    assert len(result.chunk_ids) >= 2
    assert result.vector_count == len(result.chunk_ids)
    assert result.bm25_count == len(result.chunk_ids)
    assert integrity_store.should_skip(result.content_hash)
    manifest = manifest_store.get_by_source(str(pdf_path), "manuals")
    assert manifest is not None
    assert manifest.document_id == result.document.id
    assert manifest.content_hash == result.content_hash
    assert manifest.chunk_ids == result.chunk_ids
    assert manifest.vector_store_ids == result.chunk_ids
    assert manifest.bm25_doc_ids == result.chunk_ids

    stored_records = vector_store.get_by_ids(result.chunk_ids)
    assert len(stored_records) == len(result.chunk_ids)
    assert stored_records[0].metadata["source"] == str(pdf_path)
    assert stored_records[0].metadata["collection"] == "manuals"
    assert stored_records[0].metadata["chunk_index"] == 0
    assert stored_records[0].embedding_dim == 8

    bm25_results = bm25.query("alpha handbook", top_k=1)
    assert bm25_results
    assert bm25_results[0].chunk_id in result.chunk_ids
    assert bm25_results[0].sparse_score is not None

    trace_lines = (tmp_path / "traces.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(trace_lines) == 1
    trace = json.loads(trace_lines[0])
    assert trace["trace_type"] == "ingestion"
    assert {stage["stage"] for stage in trace["stages"]} >= {
        "load",
        "split",
        "embed",
        "vector_upsert",
        "bm25_upsert",
    }
    load_stage = next(stage for stage in trace["stages"] if stage["stage"] == "load")
    assert load_stage["details"]["parser"] == "injected-converter"
    assert load_stage["details"]["fallback_used"] is False
    assert load_stage["details"]["pdf_quality"]["acceptable"] is True

    skipped = pipeline.run(pdf_path, collection="manuals")
    assert skipped.skipped
    assert skipped.chunk_ids == []
    assert len((tmp_path / "traces.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_pipeline_force_reprocesses_an_unchanged_file(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")
    _, _, _, _, pipeline = _build_pipeline(tmp_path)

    first = pipeline.run(pdf_path, collection="manuals")
    skipped = pipeline.run(pdf_path, collection="manuals")
    forced = pipeline.run(pdf_path, collection="manuals", force=True)

    assert not first.skipped
    assert skipped.skipped
    assert not forced.skipped
    assert forced.content_hash == first.content_hash
    assert forced.chunk_ids == first.chunk_ids


def test_pipeline_replaces_stale_records_after_content_changes(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)

    first = pipeline.run(pdf_path, collection="manuals")
    pdf_path.write_bytes(b"%PDF-1.4 second version")
    second = pipeline.run(pdf_path, collection="manuals")

    assert first.content_hash != second.content_hash
    assert first.document is not None
    assert second.document is not None
    assert manifest_store.get_by_document_id(first.document.id) is None
    assert vector_store.get_by_ids(first.chunk_ids or []) == []
    assert bm25.get_by_ids(first.chunk_ids or []) == []
    assert integrity_store.get_record(first.content_hash) is None
    assert manifest_store.get_by_document_id(second.document.id) is not None


@pytest.mark.parametrize("force", [False, True], ids=["normal", "force"])
def test_pipeline_rejects_cross_collection_hash_collisions_before_writes(tmp_path, force):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 shared bytes")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)

    first = pipeline.run(pdf_path, collection="manuals")
    manifests_before = manifest_store.list_all()
    vector_records_before = vector_store.get_by_ids(first.chunk_ids or [])
    bm25_records_before = bm25.get_by_ids(first.chunk_ids or [])
    history_before = integrity_store.get_record(first.content_hash)

    with pytest.raises(ValueError, match="already belongs to a different source or collection"):
        pipeline.run(pdf_path, collection="archive", force=force)

    assert manifest_store.list_all() == manifests_before
    assert vector_store.get_by_ids(first.chunk_ids or []) == vector_records_before
    assert bm25.get_by_ids(first.chunk_ids or []) == bm25_records_before
    assert integrity_store.get_record(first.content_hash) == history_before


def test_pipeline_first_ingestion_avoids_empty_snapshot_reads(tmp_path):
    class ObservedChromaStore(ChromaStore):
        def __init__(self, persist_dir):
            super().__init__(persist_dir)
            self.get_by_ids_calls = 0

        def get_by_ids(self, ids):
            self.get_by_ids_calls += 1
            return super().get_by_ids(ids)

    class ObservedBM25Indexer(BM25Indexer):
        def __init__(self, persist_dir):
            super().__init__(persist_dir)
            self.get_by_ids_calls = 0

        def get_by_ids(self, ids):
            self.get_by_ids_calls += 1
            return super().get_by_ids(ids)

    class ObservedIntegrityStore(SQLiteFileIntegrityStore):
        def __init__(self, db_path):
            super().__init__(db_path)
            self.get_record_calls = 0

        def get_record(self, file_hash):
            self.get_record_calls += 1
            return super().get_record(file_hash)

    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first ingestion")
    vector_store = ObservedChromaStore(tmp_path / "chroma")
    bm25 = ObservedBM25Indexer(tmp_path / "bm25")
    integrity_store = ObservedIntegrityStore(tmp_path / "history.sqlite3")
    pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "Alpha beta handbook"),
        splitter=RecursiveSplitter(chunk_size=24, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=JsonIndexManifestStore(tmp_path / "manifests.json"),
    )

    result = pipeline.run(pdf_path, collection="manuals")

    assert result.chunk_ids
    assert vector_store.get_by_ids_calls == 0
    assert bm25.get_by_ids_calls == 0
    assert integrity_store.get_record_calls == 3


def test_pipeline_force_removes_all_duplicate_stale_versions(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 rebuilt version")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)
    shared_id = f"{compute_file_sha256(pdf_path)}:0"
    stale_only_id = "stale-one:0"
    stale_manifests = [
        IndexManifest(
            document_id="stale-one",
            collection="manuals",
            source_path=str(pdf_path),
            content_hash="stale-hash-one",
            chunk_ids=[shared_id, stale_only_id],
            vector_store_ids=[shared_id, stale_only_id],
            bm25_doc_ids=[shared_id, stale_only_id],
        ),
        IndexManifest(
            document_id="stale-two",
            collection="manuals",
            source_path=str(pdf_path),
            content_hash="stale-hash-two",
            chunk_ids=["stale-two:0"],
            vector_store_ids=["stale-two:0"],
            bm25_doc_ids=["stale-two:0"],
        ),
    ]
    stale_records = [
        ChunkRecord(chunk_id=chunk_id, text="stale", metadata={"collection": "manuals"})
        for manifest in stale_manifests
        for chunk_id in manifest.chunk_ids
    ]
    vector_store.upsert(stale_records)
    bm25.upsert(stale_records)
    for manifest in stale_manifests:
        manifest_store.upsert(manifest)
        integrity_store.mark_success(pdf_path, file_hash=manifest.content_hash)

    rebuilt = pipeline.run(pdf_path, collection="manuals", force=True)

    assert rebuilt.document is not None
    assert all(
        manifest_store.get_by_document_id(manifest.document_id) is None
        for manifest in stale_manifests
    )
    stale_only_ids = [
        chunk_id
        for manifest in stale_manifests
        for chunk_id in manifest.chunk_ids
        if chunk_id != shared_id
    ]
    assert vector_store.get_by_ids(stale_only_ids) == []
    assert bm25.get_by_ids(stale_only_ids) == []
    assert vector_store.get_by_ids([shared_id])
    assert bm25.get_by_ids([shared_id])
    assert all(
        integrity_store.get_record(manifest.content_hash) is None for manifest in stale_manifests
    )
    assert manifest_store.get_by_document_id(rebuilt.document.id) is not None
    assert vector_store.get_by_ids(rebuilt.chunk_ids or [])
    assert bm25.get_by_ids(rebuilt.chunk_ids or [])


def _build_pipeline(tmp_path):
    vector_store = ChromaStore(tmp_path / "chroma")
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
    return vector_store, bm25, integrity_store, manifest_store, pipeline
