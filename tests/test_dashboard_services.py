# 功能：验证 Dashboard 服务的数据总览、文档浏览、管理操作和评估编排。
from __future__ import annotations

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.dashboard.services import DashboardFactories, DashboardService
from agent_mini.ingestion.document_manager import ReconcileReport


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
