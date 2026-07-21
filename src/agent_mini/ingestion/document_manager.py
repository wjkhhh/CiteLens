# 功能：基于 IndexManifest 协调文档在向量库、BM25 和摄取历史中的删除与一致性检查。
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.base import BaseVectorStore


class DocumentManagerError(RuntimeError):
    """Raised when reconciliation cannot safely query an index provider."""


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
class DuplicateSourceGroup:
    source_path: str
    collection: str
    document_ids: list[str]


@dataclass(frozen=True)
class ReconcileReport:
    manifest_count: int
    missing_vector_ids: dict[str, list[str]] = field(default_factory=dict)
    missing_bm25_ids: dict[str, list[str]] = field(default_factory=dict)
    duplicate_source_manifests: list[DuplicateSourceGroup] = field(default_factory=list)


@dataclass(frozen=True)
class DocumentRebuildResult:
    source_path: str
    collection: str
    status: str
    document_id: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class RepairReport:
    before: ReconcileReport
    after: ReconcileReport
    results: list[DocumentRebuildResult] = field(default_factory=list)


class DocumentManager:
    """Coordinates document-level operations across storage components."""

    def __init__(
        self,
        *,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        manifest_store: JsonIndexManifestStore,
        ingestion_pipeline: IngestionPipeline | None = None,
    ) -> None:
        self.vector_store = vector_store
        self.bm25 = bm25
        self.integrity_store = integrity_store
        self.manifest_store = manifest_store
        self.ingestion_pipeline = ingestion_pipeline

    def recover_pending_transactions(self) -> list[object]:
        """Restores interrupted ingestion transactions through the configured pipeline."""

        if self.ingestion_pipeline is None:
            return []
        return list(self.ingestion_pipeline.recover_pending_transactions())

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

    def rebuild_by_source(
        self,
        source_path: str,
        *,
        collection: str = "default",
    ) -> DocumentRebuildResult:
        manifests = self.manifest_store.list_by_source(source_path, collection)
        if not manifests:
            return DocumentRebuildResult(
                source_path=source_path,
                collection=collection,
                status="not_indexed",
            )

        document_id = manifests[0].document_id
        if not Path(source_path).exists():
            return DocumentRebuildResult(
                source_path=source_path,
                collection=collection,
                status="source_missing",
                document_id=document_id,
            )

        if self.ingestion_pipeline is None:
            return DocumentRebuildResult(
                source_path=source_path,
                collection=collection,
                status="failed",
                document_id=document_id,
                error="RuntimeError: Ingestion pipeline is not configured.",
            )

        try:
            result = self.ingestion_pipeline.run(
                source_path,
                collection=collection,
                force=True,
            )
        except Exception as exc:
            return DocumentRebuildResult(
                source_path=source_path,
                collection=collection,
                status="failed",
                document_id=document_id,
                error=f"{type(exc).__name__}: {exc}",
            )

        return DocumentRebuildResult(
            source_path=source_path,
            collection=collection,
            status="rebuilt",
            document_id=result.document.id,
        )

    def repair(self) -> RepairReport:
        before = self.reconcile()
        targets: set[tuple[str, str]] = set()

        for document_id in set(before.missing_vector_ids) | set(before.missing_bm25_ids):
            manifest = self.manifest_store.get_by_document_id(document_id)
            if manifest is not None:
                targets.add((manifest.source_path, manifest.collection))

        for group in before.duplicate_source_manifests:
            targets.add((group.source_path, group.collection))

        results = [
            self.rebuild_by_source(source_path, collection=collection)
            for source_path, collection in sorted(targets)
        ]
        return RepairReport(
            before=before,
            after=self.reconcile(),
            results=results,
        )

    def reconcile(self) -> ReconcileReport:
        try:
            return self._reconcile()
        except Exception as exc:
            raise DocumentManagerError(
                f"Document reconciliation failed: {type(exc).__name__}"
            ) from exc

    def _reconcile(self) -> ReconcileReport:
        missing_vector_ids: dict[str, list[str]] = {}
        missing_bm25_ids: dict[str, list[str]] = {}
        manifests = self.manifest_store.list_all()
        duplicate_document_ids: dict[tuple[str, str], list[str]] = {}
        for manifest in manifests:
            duplicate_document_ids.setdefault(
                (manifest.source_path, manifest.collection), []
            ).append(manifest.document_id)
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

        duplicate_source_manifests = [
            DuplicateSourceGroup(
                source_path=source_path,
                collection=collection,
                document_ids=sorted(document_ids),
            )
            for (source_path, collection), document_ids in sorted(duplicate_document_ids.items())
            if len(document_ids) > 1
        ]
        return ReconcileReport(
            manifest_count=len(manifests),
            missing_vector_ids=missing_vector_ids,
            missing_bm25_ids=missing_bm25_ids,
            duplicate_source_manifests=duplicate_source_manifests,
        )
