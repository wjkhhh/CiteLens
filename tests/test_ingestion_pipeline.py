# 功能：验证阶段 C 摄取管线能完成切分、编码、索引、追踪和重复摄取跳过。
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping

import pytest

from agent_mini.core.types import ChunkRecord, Document, IndexManifest
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore, compute_file_sha256
from agent_mini.ingestion.image_caption_service import (
    ImageCaptionExtractionReport,
    ImageCaptionExtractionResult,
)
from agent_mini.ingestion.loaders.base import BaseLoader
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.ingestion.transaction import IngestionTransactionError
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.chroma import ChromaStore


class _FailedCaptionService:
    provider_secret_response = "provider-secret-response"

    def __call__(self, _path):
        return ImageCaptionExtractionResult(
            captions=(),
            report=ImageCaptionExtractionReport(
                enabled=True,
                discovered=1,
                eligible=1,
                unique_requests=1,
                succeeded=0,
                failed=1,
                skipped=0,
                reasons={"provider_error": 1},
            ),
        )


class _ChangingEnabledReport(Mapping[str, object]):
    def __init__(self) -> None:
        self._enabled_reads = 0
        self._values = _safe_caption_report()

    def __getitem__(self, key: str) -> object:
        if key == "enabled":
            self._enabled_reads += 1
            if self._enabled_reads > 1:
                return "provider-secret-response"
        return self._values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)


class _RaisingGetReport(Mapping[str, object]):
    def __getitem__(self, key: str) -> object:
        return _safe_caption_report()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(_safe_caption_report())

    def __len__(self) -> int:
        return len(_safe_caption_report())

    def get(self, key: str, default: object = None) -> object:
        raise RuntimeError("provider-secret-response")


class _RaisingItemsReasons(Mapping[str, object]):
    def __getitem__(self, key: str) -> object:
        return {"provider_error": 1}[key]

    def __iter__(self) -> Iterator[str]:
        return iter(("provider_error",))

    def __len__(self) -> int:
        return 1

    def items(self):
        raise RuntimeError("provider-secret-response")


class _CaptionReportLoader(BaseLoader):
    def __init__(self, report: Mapping[str, object]) -> None:
        self.report = report

    def load(self, path, *, collection="default"):
        return Document(
            id="document-id",
            source=str(path),
            text="原始正文",
            metadata={"image_caption_report": self.report},
            collection=collection,
        )


class _MemoryRecordStore:
    def __init__(self) -> None:
        self.records: dict[str, ChunkRecord] = {}

    def upsert(self, records: list[ChunkRecord]) -> int:
        self.records.update({record.chunk_id: record for record in records})
        return len(records)

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        return [self.records[record_id] for record_id in ids if record_id in self.records]

    def delete_by_ids(self, ids: list[str]) -> int:
        deleted = 0
        for record_id in ids:
            if self.records.pop(record_id, None) is not None:
                deleted += 1
        return deleted


def _safe_caption_report(**overrides: object) -> dict[str, object]:
    return {
        "enabled": True,
        "discovered": 1,
        "eligible": 1,
        "unique_requests": 1,
        "succeeded": 0,
        "failed": 1,
        "skipped": 0,
        "reasons": {"provider_error": 1},
        **overrides,
    }


def _ingest_with_caption_report(tmp_path, report: Mapping[str, object]) -> dict[str, object]:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    trace_path = tmp_path / "traces.jsonl"
    pipeline = IngestionPipeline(
        loader=_CaptionReportLoader(report),
        splitter=RecursiveSplitter(chunk_size=1000, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=_MemoryRecordStore(),
        bm25=_MemoryRecordStore(),
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        trace_logger=JsonlTraceLogger(trace_path),
    )
    result = pipeline.run(pdf_path)
    assert result.document is not None
    return json.loads(trace_path.read_text(encoding="utf-8"))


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


def test_pipeline_records_caption_enrichment_and_indexes_caption_text(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    trace_path = tmp_path / "traces.jsonl"
    bm25 = BM25Indexer(tmp_path / "bm25")
    pipeline = IngestionPipeline(
        loader=PdfLoader(
            converter=lambda _: "原始正文",
            image_caption_extractor=lambda _: [
                {
                    "image_id": "img-1",
                    "source_ref": "images/1.png",
                    "caption": "涡轮泵结构示意图",
                }
            ],
        ),
        splitter=RecursiveSplitter(chunk_size=1000, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=ChromaStore(tmp_path / "chroma"),
        bm25=bm25,
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        trace_logger=JsonlTraceLogger(trace_path),
        include_image_captions=True,
        max_caption_chars=100,
    )

    result = pipeline.run(pdf_path)

    assert bm25.query("涡轮泵结构", top_k=1)[0].text != ""
    stored = ChromaStore(tmp_path / "chroma").get_by_ids(result.chunk_ids or [])[0]
    assert stored.index_text is not None
    assert "涡轮泵结构示意图" in stored.index_text
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    stage = next(item for item in trace["stages"] if item["stage"] == "caption_enrichment")
    assert stage["details"] == {
        "enabled": True,
        "caption_count": 1,
        "enhanced_chunk_count": 1,
    }


def test_ingestion_trace_load_stage_contains_safe_caption_report(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    trace_path = tmp_path / "traces.jsonl"
    pipeline = IngestionPipeline(
        loader=PdfLoader(
            converter=lambda _: "原始正文",
            image_caption_extractor=_FailedCaptionService(),
        ),
        splitter=RecursiveSplitter(chunk_size=1000, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=ChromaStore(tmp_path / "chroma"),
        bm25=BM25Indexer(tmp_path / "bm25"),
        integrity_store=SQLiteFileIntegrityStore(tmp_path / "history.sqlite3"),
        trace_logger=JsonlTraceLogger(trace_path),
    )

    pipeline.run(pdf_path)

    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    load_stage = next(item for item in trace["stages"] if item["stage"] == "load")
    assert load_stage["details"]["image_caption_report"] == {
        "enabled": True,
        "discovered": 1,
        "eligible": 1,
        "unique_requests": 1,
        "succeeded": 0,
        "failed": 1,
        "skipped": 0,
        "reasons": {"provider_error": 1},
    }
    assert "provider-secret-response" not in str(trace)


def test_ingestion_trace_snapshots_stateful_caption_report_once(tmp_path):
    trace = _ingest_with_caption_report(tmp_path, _ChangingEnabledReport())

    load_stage = next(item for item in trace["stages"] if item["stage"] == "load")
    assert load_stage["details"]["image_caption_report"]["enabled"] is True
    assert "provider-secret-response" not in str(trace)


@pytest.mark.parametrize(
    "report",
    [
        pytest.param(_RaisingGetReport(), id="get-raises"),
        pytest.param(
            _safe_caption_report(reasons=_RaisingItemsReasons()),
            id="items-raises",
        ),
    ],
)
def test_ingestion_trace_drops_exceptional_caption_report_without_failing_ingestion(
    tmp_path, report
):
    trace = _ingest_with_caption_report(tmp_path, report)

    load_stage = next(item for item in trace["stages"] if item["stage"] == "load")
    assert "image_caption_report" not in load_stage["details"]
    assert "provider-secret-response" not in str(trace)


def test_ingestion_trace_drops_unknown_sensitive_caption_report_fields(tmp_path):
    trace = _ingest_with_caption_report(
        tmp_path,
        _safe_caption_report(
            raw_response=b"provider-secret-response",
            prompt="provider-secret-prompt",
            reasons={
                "provider_error": 1,
                "provider-secret-response": 1,
            },
        ),
    )

    load_stage = next(item for item in trace["stages"] if item["stage"] == "load")
    assert load_stage["details"]["image_caption_report"] == _safe_caption_report()
    assert "provider-secret" not in str(trace)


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


@pytest.mark.parametrize("force", [False, True], ids=["normal", "force"])
def test_pipeline_rejects_same_hash_for_different_sources_with_non_hash_document_ids(
    tmp_path,
    force,
):
    first_path = tmp_path / "first.pdf"
    second_path = tmp_path / "second.pdf"
    first_path.write_bytes(b"%PDF-1.4 shared bytes")
    second_path.write_bytes(b"%PDF-1.4 shared bytes")
    loader = _NonHashDocumentIdLoader()
    splitter = RecursiveSplitter(chunk_size=24, chunk_overlap=0)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    pipeline = IngestionPipeline(
        loader=loader,
        splitter=splitter,
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )

    first = pipeline.run(first_path, collection="manuals")
    assert first.document is not None
    assert first.document.id == "document:first.pdf"
    first_manifest = manifest_store.get_by_document_id(first.document.id)
    first_vectors = vector_store.get_by_ids(first.chunk_ids or [])
    first_bm25 = bm25.get_by_ids(first.chunk_ids or [])
    history_before = integrity_store.get_record(first.content_hash)
    second_document = loader.load(second_path, collection="manuals")
    second_ids = [chunk.id for chunk in splitter.split(second_document)]

    with pytest.raises(ValueError, match="already belongs to a different source or collection"):
        pipeline.run(second_path, collection="manuals", force=force)

    assert manifest_store.list_all() == [first_manifest]
    assert manifest_store.get_by_document_id(second_document.id) is None
    assert vector_store.get_by_ids(first.chunk_ids or []) == first_vectors
    assert bm25.get_by_ids(first.chunk_ids or []) == first_bm25
    assert vector_store.get_by_ids(second_ids) == []
    assert bm25.get_by_ids(second_ids) == []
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


@pytest.mark.parametrize(
    ("target", "operation"),
    [
        ("bm25", "upsert"),
        ("history", "mark_success"),
        ("manifest", "upsert"),
        ("bm25", "delete_by_ids"),
    ],
    ids=["bm25-upsert", "history-success", "manifest-upsert", "stale-cleanup"],
)
def test_pipeline_restores_previous_version_after_storage_failure(tmp_path, target, operation):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)
    first = pipeline.run(pdf_path, collection="manuals")
    old_ids = first.chunk_ids or []
    manifests_before = manifest_store.list_all()
    vectors_before = vector_store.get_by_ids(old_ids)
    bm25_before = bm25.get_by_ids(old_ids)
    history_before = integrity_store.get_record(first.content_hash)

    pdf_path.write_bytes(b"%PDF-1.4 replacement version")
    injected_error = RuntimeError(f"injected {target}.{operation} failure")
    stores = {
        "vector": vector_store,
        "bm25": bm25,
        "history": integrity_store,
        "manifest": manifest_store,
    }
    stores[target] = _FailOnceStore(stores[target], operation, injected_error)
    failing_pipeline = _pipeline_for_stores(
        vector_store=stores["vector"],
        bm25=stores["bm25"],
        integrity_store=stores["history"],
        manifest_store=stores["manifest"],
    )
    new_ids = _expected_chunk_ids(failing_pipeline, pdf_path, collection="manuals")
    current_hash = compute_file_sha256(pdf_path)

    with pytest.raises(IngestionTransactionError) as caught:
        failing_pipeline.run(pdf_path, collection="manuals")

    assert caught.value.original_error is injected_error
    assert manifest_store.list_all() == manifests_before
    assert vector_store.get_by_ids(old_ids) == vectors_before
    assert bm25.get_by_ids(old_ids) == bm25_before
    assert integrity_store.get_record(first.content_hash) == history_before
    assert vector_store.get_by_ids(new_ids) == []
    assert bm25.get_by_ids(new_ids) == []
    assert integrity_store.get_record(current_hash) is None


def test_pipeline_attempts_every_compensation_step_after_partial_failure(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)
    pipeline.run(pdf_path, collection="manuals")
    pdf_path.write_bytes(b"%PDF-1.4 replacement version")
    ingestion_error = RuntimeError("injected bm25 upsert failure")
    compensation_error = RuntimeError("injected vector deletion failure")
    failing_pipeline = _pipeline_for_stores(
        vector_store=_FailOnceStore(vector_store, "delete_by_ids", compensation_error),
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=JsonlTraceLogger(tmp_path / "traces.jsonl"),
    )

    with pytest.raises(IngestionTransactionError) as caught:
        failing_pipeline.run(pdf_path, collection="manuals")

    error = caught.value
    expected_steps = [
        "delete_new_vectors",
        "delete_new_bm25",
        "delete_new_manifest",
        "remove_current_history",
        "restore_old_vectors",
        "restore_old_bm25",
        "restore_old_history",
        "restore_old_manifests",
    ]
    assert error.original_error is ingestion_error
    assert error.__cause__ is ingestion_error
    assert [result.name for result in error.compensation] == expected_steps
    assert error.compensation[0].succeeded is False
    assert error.compensation[0].error == "RuntimeError"
    assert all(result.succeeded for result in error.compensation[1:])

    trace = json.loads((tmp_path / "traces.jsonl").read_text(encoding="utf-8"))
    compensation_stage = next(
        stage for stage in trace["stages"] if stage["stage"] == "compensation"
    )
    assert compensation_stage["details"] == {
        "steps": [
            {"name": result.name, "succeeded": result.succeeded} for result in error.compensation
        ]
    }


def test_pipeline_without_manifest_compensates_partial_writes(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    ingestion_error = RuntimeError("injected no-manifest bm25 failure")
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=None,
    )
    new_ids = _expected_chunk_ids(pipeline, pdf_path, collection="manuals")
    current_hash = compute_file_sha256(pdf_path)

    with pytest.raises(IngestionTransactionError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    assert caught.value.original_error is ingestion_error
    assert vector_store.get_by_ids(new_ids) == []
    assert bm25.get_by_ids(new_ids) == []
    history = integrity_store.get_record(current_hash)
    assert history is not None
    assert history.status == "failed"
    assert history.error_msg == "RuntimeError"
    assert all(
        result.error is None or result.error == "RuntimeError"
        for result in caught.value.compensation
    )


def test_pipeline_without_manifest_restores_existing_state_on_failure(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 unchanged version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    first_pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "old handbook"),
        splitter=RecursiveSplitter(chunk_size=24, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=None,
    )
    first = first_pipeline.run(pdf_path, collection="manuals")
    old_vectors = vector_store.get_by_ids(first.chunk_ids or [])
    old_bm25 = bm25.get_by_ids(first.chunk_ids or [])
    old_history = integrity_store.get_record(first.content_hash)
    ingestion_error = RuntimeError("injected no-manifest replacement failure")
    failing_pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "new handbook"),
        splitter=RecursiveSplitter(chunk_size=24, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=None,
    )

    with pytest.raises(IngestionTransactionError) as caught:
        failing_pipeline.run(pdf_path, collection="manuals", force=True)

    assert caught.value.original_error is ingestion_error
    assert vector_store.get_by_ids(first.chunk_ids or []) == old_vectors
    assert bm25.get_by_ids(first.chunk_ids or []) == old_bm25
    assert integrity_store.get_record(first.content_hash) == old_history


def test_pipeline_first_ingestion_failure_removes_partial_state_and_marks_failed(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    injected_error = RuntimeError("injected first-ingestion bm25 failure")
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", injected_error),
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )
    new_ids = _expected_chunk_ids(pipeline, pdf_path, collection="manuals")
    current_hash = compute_file_sha256(pdf_path)

    with pytest.raises(IngestionTransactionError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    assert caught.value.original_error is injected_error
    assert vector_store.get_by_ids(new_ids) == []
    assert bm25.count() == 0
    assert manifest_store.list_all() == []
    history = integrity_store.get_record(current_hash)
    assert history is not None
    assert history.status == "failed"
    assert history.error_msg == "RuntimeError"


@pytest.mark.parametrize("with_manifest", [True, False], ids=["manifest", "no-manifest"])
def test_pipeline_trace_failure_during_ingestion_preserves_original_error(tmp_path, with_manifest):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json") if with_manifest else None
    ingestion_error = RuntimeError("primary ingestion failure")
    trace_error = RuntimeError("secondary trace failure")
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=_RaisingTraceLogger(trace_error),
    )

    with pytest.raises(IngestionTransactionError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    error = caught.value
    assert error.original_error is ingestion_error
    assert error.__cause__ is ingestion_error
    trace_result = next(
        result for result in error.compensation if result.name == "write_error_trace"
    )
    assert trace_result.succeeded is False
    assert trace_result.error == "RuntimeError"


def test_pipeline_mark_failed_failure_is_aggregated_without_replacing_original(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    ingestion_error = RuntimeError("primary ingestion failure")
    history_error = RuntimeError("secondary history failure")
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=_FailOnceStore(integrity_store, "mark_failed", history_error),
        manifest_store=JsonIndexManifestStore(tmp_path / "manifests.json"),
    )

    with pytest.raises(IngestionTransactionError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    error = caught.value
    assert error.original_error is ingestion_error
    assert error.__cause__ is ingestion_error
    history_result = next(
        result for result in error.compensation if result.name == "mark_failed_history"
    )
    assert history_result.succeeded is False
    assert history_result.error == "RuntimeError"
    assert integrity_store.get_record(compute_file_sha256(pdf_path)) is None


def test_pipeline_force_failure_before_manifest_creation_does_not_delete_old_manifest(
    tmp_path,
):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 unchanged version")
    vector_store, bm25, integrity_store, manifest_store, pipeline = _build_pipeline(tmp_path)
    first = pipeline.run(pdf_path, collection="manuals")
    manifests_before = manifest_store.list_all()
    ingestion_error = RuntimeError("injected force bm25 failure")
    restore_error = RuntimeError("injected manifest restore failure")
    failing_pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=_FailOnceStore(manifest_store, "upsert", restore_error),
    )

    with pytest.raises(IngestionTransactionError) as caught:
        failing_pipeline.run(pdf_path, collection="manuals", force=True)

    error = caught.value
    assert error.original_error is ingestion_error
    assert error.__cause__ is ingestion_error
    assert manifest_store.list_all() == manifests_before
    assert manifest_store.get_by_document_id(first.content_hash) == manifests_before[0]
    restore_result = next(
        result for result in error.compensation if result.name == "restore_old_manifests"
    )
    assert restore_result.succeeded is False


def test_pipeline_failure_outputs_only_safe_exception_summaries(tmp_path):
    secret = "secret response body"
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    ingestion_error = RuntimeError(secret)
    compensation_error = ValueError(secret)
    trace_path = tmp_path / "traces.jsonl"
    pipeline = _pipeline_for_stores(
        vector_store=_FailOnceStore(vector_store, "delete_by_ids", compensation_error),
        bm25=_FailOnceStore(bm25, "upsert", ingestion_error),
        integrity_store=integrity_store,
        manifest_store=JsonIndexManifestStore(tmp_path / "manifests.json"),
        trace_logger=JsonlTraceLogger(trace_path),
    )

    with pytest.raises(IngestionTransactionError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    error = caught.value
    assert error.original_error is ingestion_error
    assert error.__cause__ is ingestion_error
    assert str(error) == "Ingestion failed: RuntimeError"
    assert secret not in str(error)
    assert all(secret not in (result.error or "") for result in error.compensation)
    failed_delete = next(
        result for result in error.compensation if result.name == "delete_new_vectors"
    )
    assert failed_delete.error == "ValueError"
    history = integrity_store.get_record(compute_file_sha256(pdf_path))
    assert history is not None
    assert history.error_msg == "RuntimeError"
    trace_text = trace_path.read_text(encoding="utf-8")
    assert secret not in trace_text
    trace = json.loads(trace_text)
    error_stage = next(stage for stage in trace["stages"] if stage["stage"] == "error")
    assert error_stage["error"] == "RuntimeError"


def test_pipeline_trace_write_failure_does_not_roll_back_committed_stores(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 first version")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    trace_error = RuntimeError("injected trace write failure")
    trace_logger = _RaisingTraceLogger(trace_error)
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=trace_logger,
    )
    new_ids = _expected_chunk_ids(pipeline, pdf_path, collection="manuals")
    current_hash = compute_file_sha256(pdf_path)

    with pytest.raises(RuntimeError) as caught:
        pipeline.run(pdf_path, collection="manuals")

    assert caught.value is trace_error
    assert trace_logger.write_calls == 1
    assert vector_store.get_by_ids(new_ids)
    assert bm25.get_by_ids(new_ids)
    assert manifest_store.get_by_document_id(current_hash) is not None
    history = integrity_store.get_record(current_hash)
    assert history is not None
    assert history.status == "success"


def _build_pipeline(tmp_path):
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    pipeline = _pipeline_for_stores(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
    )
    return vector_store, bm25, integrity_store, manifest_store, pipeline


def _pipeline_for_stores(*, vector_store, bm25, integrity_store, manifest_store, trace_logger=None):
    return IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "Alpha beta handbook"),
        splitter=RecursiveSplitter(chunk_size=24, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=trace_logger,
    )


def _expected_chunk_ids(pipeline, pdf_path, *, collection):
    document = pipeline.loader.load(pdf_path, collection=collection)
    return [chunk.id for chunk in pipeline.splitter.split(document)]


class _FailOnceStore:
    def __init__(self, delegate, operation, error):
        self._delegate = delegate
        self._operation = operation
        self._error = error
        self._raised = False

    def __getattr__(self, name):
        attribute = getattr(self._delegate, name)
        if name != self._operation or not callable(attribute):
            return attribute

        def fail_once(*args, **kwargs):
            if not self._raised:
                self._raised = True
                raise self._error
            return attribute(*args, **kwargs)

        return fail_once


class _RaisingTraceLogger:
    def __init__(self, error):
        self.error = error
        self.write_calls = 0

    def write(self, trace):
        self.write_calls += 1
        raise self.error


class _NonHashDocumentIdLoader(BaseLoader):
    def load(self, path, *, collection="default"):
        source_path = str(path)
        return Document(
            id=f"document:{path.name}",
            source=source_path,
            text="Alpha beta handbook",
            metadata={"source": source_path, "source_path": source_path},
            collection=collection,
        )
