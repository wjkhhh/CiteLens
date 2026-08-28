# 功能：为本地 Dashboard 提供延迟初始化的总览、文档浏览与后续管理操作入口。
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.dashboard.models import OperationResult
from agent_mini.providers.factory import (
    create_bm25,
    create_document_manager,
    create_manifest_store,
    create_vector_store,
)

Factory = Callable[[Settings], Any]


@dataclass(frozen=True)
class DashboardFactories:
    manifest_store: Factory = create_manifest_store
    vector_store: Factory = create_vector_store
    bm25: Factory = create_bm25
    document_manager: Factory = create_document_manager


class DashboardService:
    def __init__(
        self,
        settings: Settings,
        *,
        factories: DashboardFactories | None = None,
    ) -> None:
        self.settings = settings
        self.factories = factories or DashboardFactories()

    def system_overview(self) -> dict[str, Any]:
        manifest_store = self.factories.manifest_store(self.settings)
        vector_store = self.factories.vector_store(self.settings)
        bm25 = self.factories.bm25(self.settings)
        manager = self.factories.document_manager(self.settings)
        manifests = manifest_store.list_all()
        vector_ids = [item for manifest in manifests for item in manifest.vector_store_ids]
        bm25_ids = [item for manifest in manifests for item in manifest.bm25_doc_ids]
        report = manager.reconcile()
        return {
            "providers": {
                "embedding": self.settings.embedding_provider,
                "vector_store": self.settings.vector_store_provider,
                "sparse_store": self.settings.sparse_store_provider,
                "reranker": self.settings.reranker_provider,
                "llm": self.settings.llm_provider,
            },
            "documents": len(manifests),
            "expected_chunks": sum(len(manifest.chunk_ids) for manifest in manifests),
            "present_vector_records": len(vector_store.get_by_ids(vector_ids)),
            "present_bm25_records": len(bm25.get_by_ids(bm25_ids)),
            "consistent": not (
                report.missing_vector_ids
                or report.missing_bm25_ids
                or report.duplicate_source_manifests
            ),
            "reconcile": {
                "missing_vector_ids": report.missing_vector_ids,
                "missing_bm25_ids": report.missing_bm25_ids,
                "duplicate_source_count": len(report.duplicate_source_manifests),
            },
        }

    def list_documents(self, collection: str | None = None) -> list[dict[str, Any]]:
        manifests = self.factories.manifest_store(self.settings).list_all()
        vector_store = self.factories.vector_store(self.settings)
        bm25 = self.factories.bm25(self.settings)
        documents: list[dict[str, Any]] = []
        for manifest in manifests:
            if collection is not None and manifest.collection != collection:
                continue
            payload = manifest.to_dict()
            payload.update(
                {
                    "chunk_count": len(manifest.chunk_ids),
                    "vector_record_count": len(vector_store.get_by_ids(manifest.vector_store_ids)),
                    "bm25_record_count": len(bm25.get_by_ids(manifest.bm25_doc_ids)),
                }
            )
            documents.append(payload)
        return sorted(documents, key=lambda item: str(item["source_path"]))

    def get_document(self, document_id: str) -> OperationResult:
        manifest: IndexManifest | None = self.factories.manifest_store(
            self.settings
        ).get_by_document_id(document_id)
        if manifest is None:
            return OperationResult(status="skip", message="document_not_found")

        vector_records = {
            record.chunk_id: record
            for record in self.factories.vector_store(self.settings).get_by_ids(
                manifest.vector_store_ids
            )
        }
        bm25_records = {
            record.chunk_id: record
            for record in self.factories.bm25(self.settings).get_by_ids(manifest.bm25_doc_ids)
        }
        chunks = [
            _display_chunk(
                chunk_id,
                vector_records.get(chunk_id),
                bm25_records.get(chunk_id),
            )
            for chunk_id in manifest.chunk_ids
        ]
        return OperationResult(
            status="ok",
            message="document_loaded",
            payload={"manifest": manifest.to_dict(), "chunks": chunks},
        )


def _display_chunk(
    chunk_id: str,
    vector_record: ChunkRecord | None,
    bm25_record: ChunkRecord | None,
) -> dict[str, Any]:
    record = vector_record or bm25_record
    if record is None:
        return {
            "chunk_id": chunk_id,
            "text": None,
            "metadata": {},
            "image_captions": [],
            "storage": "missing",
        }
    metadata = dict(record.metadata)
    return {
        "chunk_id": chunk_id,
        "text": record.text,
        "metadata": metadata,
        "image_captions": list(metadata.get("image_captions", [])),
        "storage": "vector" if vector_record is not None else "bm25",
    }
