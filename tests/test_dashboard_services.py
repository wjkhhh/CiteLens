# 功能：验证 Dashboard 服务的数据总览、文档浏览、管理操作和评估编排。
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord, IndexManifest, RetrievalResult
from agent_mini.dashboard.services import DashboardFactories, DashboardService
from agent_mini.ingestion.document_manager import (
    DocumentDeleteResult,
    DocumentRebuildResult,
    ReconcileReport,
    RepairReport,
)
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput
from agent_mini.providers import ProviderConfigError
from agent_mini.retrieval.pipeline import RetrievalResponse


class FakeManifestStore:
    def __init__(self, manifests: list[IndexManifest]) -> None:
        self.manifests = manifests

    def list_all(self) -> list[IndexManifest]:
        return list(self.manifests)

    def get_by_document_id(self, document_id: str) -> IndexManifest | None:
        return next((item for item in self.manifests if item.document_id == document_id), None)


class FakeRecordStore:
    def __init__(self, records: list[ChunkRecord]) -> None:
        self.records = {record.chunk_id: record for record in records}

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        return [self.records[item] for item in ids if item in self.records]


class FakeManager:
    def __init__(self, report: ReconcileReport) -> None:
        self.report = report

    def reconcile(self) -> ReconcileReport:
        return self.report


def _service() -> DashboardService:
    manifests = [
        IndexManifest(
            document_id="doc-b",
            collection="manuals",
            source_path="b.pdf",
            content_hash="hash-b",
            chunk_ids=["b-1"],
            vector_store_ids=["b-1"],
            bm25_doc_ids=["b-1"],
        ),
        IndexManifest(
            document_id="doc-a",
            collection="manuals",
            source_path="a.pdf",
            content_hash="hash-a",
            chunk_ids=["a-1", "a-2"],
            vector_store_ids=["a-1", "a-2"],
            bm25_doc_ids=["a-1", "a-2"],
        ),
    ]
    caption = {
        "image_id": "img-1",
        "page": 1,
        "source_ref": "images/1.png",
        "caption": "架构图",
        "provider": None,
        "confidence": None,
    }
    vector = FakeRecordStore(
        [
            ChunkRecord("a-1", "A one", metadata={"image_captions": [caption]}),
            ChunkRecord("a-2", "A two"),
            ChunkRecord("b-1", "B one"),
        ]
    )
    bm25 = FakeRecordStore([ChunkRecord("a-1", "A one"), ChunkRecord("b-1", "B one")])
    manifest_store = FakeManifestStore(manifests)
    manager = FakeManager(
        ReconcileReport(
            manifest_count=2,
            missing_bm25_ids={"doc-a": ["a-2"]},
        )
    )
    factories = DashboardFactories(
        manifest_store=lambda _: manifest_store,
        vector_store=lambda _: vector,
        bm25=lambda _: bm25,
        document_manager=lambda _: manager,
    )
    return DashboardService(Settings(), factories=factories)


def test_system_overview_reports_provider_counts_and_consistency() -> None:
    overview = _service().system_overview()

    assert overview["providers"]["embedding"] == "hash"
    assert overview["documents"] == 2
    assert overview["expected_chunks"] == 3
    assert overview["present_vector_records"] == 3
    assert overview["present_bm25_records"] == 2
    assert overview["consistent"] is False


def test_list_documents_filters_collection_and_sorts_by_source() -> None:
    documents = _service().list_documents("manuals")

    assert [item["source_path"] for item in documents] == ["a.pdf", "b.pdf"]
    assert documents[0]["chunk_count"] == 2
    assert documents[0]["vector_record_count"] == 2
    assert documents[0]["bm25_record_count"] == 1
    assert _service().list_documents("other") == []


def test_get_document_preserves_manifest_order_text_metadata_and_captions() -> None:
    result = _service().get_document("doc-a")

    assert result.status == "ok"
    assert [item["chunk_id"] for item in result.payload["chunks"]] == ["a-1", "a-2"]
    assert [item["text"] for item in result.payload["chunks"]] == ["A one", "A two"]
    assert result.payload["chunks"][0]["image_captions"][0]["image_id"] == "img-1"
    assert result.payload["chunks"][0]["storage"] == "vector"


def test_get_document_returns_skip_for_unknown_id() -> None:
    result = _service().get_document("missing")

    assert result.status == "skip"
    assert result.message == "document_not_found"


class FakeIngestionPipeline:
    def run(self, path: Path, *, collection: str, force: bool):
        return FakeSerializable(
            {"source_path": str(path), "collection": collection, "skipped": False}
        )


class FakeRetrievalPipeline:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def query(self, text: str, *, collection: str | None, top_k: int):
        if self.error is not None:
            raise self.error
        return RetrievalResponse(
            query=text,
            answerable=True,
            answer="generated answer",
            results=[
                RetrievalResult(
                    chunk_id="chunk-1",
                    text="result text",
                    metadata={"source": "guide.pdf", "collection": collection},
                    dense_score=0.9,
                )
            ],
            citations=[],
        )


class FakeSerializable:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def to_dict(self) -> dict[str, object]:
        return dict(self.payload)


class FakeActionManager(FakeManager):
    def __init__(self) -> None:
        super().__init__(ReconcileReport(manifest_count=0))

    def repair(self) -> RepairReport:
        return RepairReport(before=self.report, after=self.report)

    def delete_by_source(self, source: str, *, collection: str) -> DocumentDeleteResult:
        return DocumentDeleteResult(source_path=source, collection=collection, found=True)

    def rebuild_by_source(self, source: str, *, collection: str) -> DocumentRebuildResult:
        return DocumentRebuildResult(source, collection, "rebuilt", document_id="doc-1")

    def recover_pending_transactions(self) -> list[object]:
        return [{"transaction_id": "tx-1"}]


def _action_service(
    tmp_path,
    *,
    retrieval_error: Exception | None = None,
    quality_factory=None,
) -> DashboardService:
    manifest_store = FakeManifestStore([])
    records = FakeRecordStore([])
    manager = FakeActionManager()
    factories = DashboardFactories(
        manifest_store=lambda _: manifest_store,
        vector_store=lambda _: records,
        bm25=lambda _: records,
        document_manager=lambda _: manager,
        ingestion_pipeline=lambda _: FakeIngestionPipeline(),
        retrieval_pipeline=lambda _: FakeRetrievalPipeline(retrieval_error),
        quality_evaluator=quality_factory
        or (lambda provider, settings: FakeDashboardQualityEvaluator()),
    )
    return DashboardService(replace(Settings(), data_dir=tmp_path / "data"), factories=factories)


@pytest.mark.parametrize(
    ("filename", "collection", "content"),
    [
        ("../secret.pdf", "manuals", b"pdf"),
        ("C:/secret.pdf", "manuals", b"pdf"),
        ("guide.txt", "manuals", b"text"),
        ("guide.pdf", "", b"pdf"),
        ("guide.pdf", "../manuals", b"pdf"),
        ("guide.pdf", ".", b"pdf"),
        ("guide.pdf", "..", b"pdf"),
        ("guide.pdf", "manuals", b""),
    ],
)
def test_save_upload_rejects_unsafe_paths_and_invalid_inputs(
    tmp_path, filename, collection, content
) -> None:
    with pytest.raises(ValueError):
        _action_service(tmp_path).save_upload(filename, content, collection)


def test_save_upload_writes_pdf_below_collection_root(tmp_path) -> None:
    service = _action_service(tmp_path)

    saved = service.save_upload("guide.pdf", b"%PDF-1.4", "manuals")

    assert saved == (tmp_path / "data" / "uploads" / "manuals" / "guide.pdf").resolve()
    assert saved.read_bytes() == b"%PDF-1.4"


def test_ingest_and_query_return_core_payloads(tmp_path) -> None:
    service = _action_service(tmp_path)
    pdf_path = service.save_upload("guide.pdf", b"%PDF-1.4", "manuals")

    ingested = service.ingest_pdf(pdf_path, "manuals", force=True)
    queried = service.query("question", "manuals", 3)

    assert ingested.status == "ok"
    assert ingested.payload["collection"] == "manuals"
    assert queried.status == "ok"
    assert queried.payload["query"] == "question"
    assert queried.payload["results"][0]["text"] == "result text"


def test_state_changing_actions_require_confirmation(tmp_path) -> None:
    service = _action_service(tmp_path)

    assert service.delete_document("guide.pdf", "manuals").message == "confirmation_required"
    assert service.reconcile(repair=True).message == "confirmation_required"
    assert service.recover().message == "confirmation_required"
    assert service.delete_document("guide.pdf", "manuals", confirmed=True).status == "ok"
    assert service.reconcile(repair=True, confirmed=True).status == "ok"
    assert service.recover(confirmed=True).status == "ok"
    assert service.rebuild_document("guide.pdf", "manuals").status == "ok"


def test_dashboard_actions_hide_raw_provider_error_messages(tmp_path) -> None:
    service = _action_service(tmp_path, retrieval_error=RuntimeError("secret provider response"))

    result = service.query("question", "manuals", 3)

    assert result.status == "error"
    assert result.message == "RuntimeError"
    assert "secret" not in str(result.to_dict())


class FakeDashboardQualityEvaluator(BaseQualityEvaluator):
    @property
    def provider_name(self) -> str:
        return "fake"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        return {"fake_faithfulness": 0.8}


def _golden_path(tmp_path) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text('{"query":"question","expected_answerable":true}\n', encoding="utf-8")
    return path


def test_dashboard_lightweight_evaluation_does_not_require_confirmation(tmp_path) -> None:
    result = _action_service(tmp_path).run_evaluation(_golden_path(tmp_path), top_k=2)

    assert result.status == "ok"
    assert result.payload["case_count"] == 1
    assert "quality" not in result.payload


def test_dashboard_external_quality_requires_explicit_confirmation(tmp_path) -> None:
    result = _action_service(tmp_path).run_evaluation(
        _golden_path(tmp_path), top_k=2, quality_provider="ragas"
    )

    assert result.status == "skip"
    assert result.message == "confirmation_required"


def test_dashboard_unavailable_quality_provider_preserves_light_results(tmp_path) -> None:
    def unavailable(provider, settings):
        raise ProviderConfigError("install extra")

    result = _action_service(tmp_path, quality_factory=unavailable).run_evaluation(
        _golden_path(tmp_path),
        top_k=2,
        quality_provider="ragas",
        confirmed_external=True,
    )

    assert result.status == "ok"
    assert result.payload["case_count"] == 1
    assert result.payload["quality"] == {
        "provider": "ragas",
        "status": "skip",
        "reason": "install extra",
    }


def test_dashboard_quality_evaluation_preserves_light_and_quality_metrics(tmp_path) -> None:
    result = _action_service(tmp_path).run_evaluation(
        _golden_path(tmp_path),
        top_k=2,
        quality_provider="ragas",
        confirmed_external=True,
    )

    assert result.status == "ok"
    assert result.payload["averages"]["result_count"] == 1.0
    assert result.payload["quality"]["provider"] == "fake"
    assert result.payload["quality"]["averages"]["fake_faithfulness"] == 0.8
