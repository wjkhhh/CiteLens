# 功能：基于 IndexManifest 协调文档在向量库、BM25 和摄取历史中的删除与一致性检查。
from __future__ import annotations

from dataclasses import dataclass, field

from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.base import BaseVectorStore


@dataclass(frozen=True)
class DocumentDeleteResult:
    source_path: str
    collection: str
    found: bool
    document_id: str | None = None
    vector_deleted: int = 0
    bm25_deleted: int = 0
    history_deleted: bool = False
    manifest_deleted: bool = False


@dataclass(frozen=True)
class ReconcileReport:
    manifest_count: int
    missing_vector_ids: dict[str, list[str]] = field(default_factory=dict)
    missing_bm25_ids: dict[str, list[str]] = field(default_factory=dict)


class DocumentManager:
    """Coordinates document-level operations across storage components."""

    def __init__(
        self,
        *,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        manifest_store: JsonIndexManifestStore,
    ) -> None:
        self.vector_store = vector_store
        self.bm25 = bm25
        self.integrity_store = integrity_store
        self.manifest_store = manifest_store

    def delete_by_source(
        self,
        source_path: str,
        *,
        collection: str = "default",
    ) -> DocumentDeleteResult:
        manifest = self.manifest_store.get_by_source(source_path, collection)
        if manifest is None:
            return DocumentDeleteResult(
                source_path=source_path,
                collection=collection,
                found=False,
            )

        vector_deleted = self.vector_store.delete_by_metadata(
            {"collection": collection, "source": source_path}
        )
        bm25_deleted = self.bm25.delete_by_ids(manifest.bm25_doc_ids)
        history_deleted = self.integrity_store.remove_record(manifest.content_hash)
        manifest_deleted = self.manifest_store.delete(manifest.document_id)
        return DocumentDeleteResult(
            source_path=source_path,
            collection=collection,
            found=True,
            document_id=manifest.document_id,
            vector_deleted=vector_deleted,
            bm25_deleted=bm25_deleted,
            history_deleted=history_deleted,
            manifest_deleted=manifest_deleted,
        )

    def reconcile(self) -> ReconcileReport:
        missing_vector_ids: dict[str, list[str]] = {}
        missing_bm25_ids: dict[str, list[str]] = {}
        manifests = self.manifest_store.list_all()
        for manifest in manifests:
            vector_existing = {
                record.chunk_id
                for record in self.vector_store.get_by_ids(manifest.vector_store_ids)
            }
            bm25_existing = {
                record.chunk_id for record in self.bm25.get_by_ids(manifest.bm25_doc_ids)
            }
            vector_missing = [
                chunk_id
                for chunk_id in manifest.vector_store_ids
                if chunk_id not in vector_existing
            ]
            bm25_missing = [
                chunk_id for chunk_id in manifest.bm25_doc_ids if chunk_id not in bm25_existing
            ]
            if vector_missing:
                missing_vector_ids[manifest.document_id] = vector_missing
            if bm25_missing:
                missing_bm25_ids[manifest.document_id] = bm25_missing
        return ReconcileReport(
            manifest_count=len(manifests),
            missing_vector_ids=missing_vector_ids,
            missing_bm25_ids=missing_bm25_ids,
        )
