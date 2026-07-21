# 功能：捕获摄取前的跨存储快照，并为失败写入执行逐步补偿和旧版本恢复。
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import IngestionRecord, SQLiteFileIntegrityStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.base import BaseVectorStore


class IndexManifestStore(Protocol):
    """Manifest operations used by the ingestion transaction."""

    def list_by_content_hash(self, content_hash: str) -> list[IndexManifest]: ...

    def list_by_source(self, source_path: str, collection: str) -> list[IndexManifest]: ...

    def upsert(self, manifest: IndexManifest) -> IndexManifest: ...

    def delete(self, document_id: str) -> bool: ...


def safe_exception_summary(error: Exception) -> str:
    """Returns an exception type without exposing its message or response payload."""

    return type(error).__name__


@dataclass(frozen=True)
class CompensationStepResult:
    name: str
    succeeded: bool
    error: str | None = None


class IngestionTransactionError(RuntimeError):
    def __init__(
        self,
        original_error: Exception,
        compensation: list[CompensationStepResult],
    ) -> None:
        super().__init__(f"Ingestion failed: {safe_exception_summary(original_error)}")
        self.original_error = original_error
        self.compensation = compensation


@dataclass(frozen=True)
class IngestionSnapshot:
    manifests: list[IndexManifest] = field(default_factory=list)
    vector_records: list[ChunkRecord] = field(default_factory=list)
    bm25_records: list[ChunkRecord] = field(default_factory=list)
    history_records: list[IngestionRecord] = field(default_factory=list)

    @classmethod
    def capture(
        cls,
        *,
        source_path: str | Path,
        collection: str,
        manifest_store: IndexManifestStore | None,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        content_hash: str | None = None,
        chunk_ids: Iterable[str] | None = None,
    ) -> IngestionSnapshot:
        if manifest_store is not None:
            manifests = manifest_store.list_by_source(str(source_path), collection)
            if not manifests:
                return cls()
            vector_ids = _unique_ids(
                record_id for manifest in manifests for record_id in manifest.vector_store_ids
            )
            bm25_ids = _unique_ids(
                record_id for manifest in manifests for record_id in manifest.bm25_doc_ids
            )
            history_hashes = [manifest.content_hash for manifest in manifests]
        else:
            manifests = []
            vector_ids = _unique_ids(chunk_ids or [])
            bm25_ids = list(vector_ids)
            history_hashes = [content_hash] if content_hash is not None else []

        history_records = [
            record
            for file_hash in history_hashes
            if (record := integrity_store.get_record(file_hash)) is not None
        ]
        return cls(
            manifests=manifests,
            vector_records=vector_store.get_by_ids(vector_ids),
            bm25_records=bm25.get_by_ids(bm25_ids),
            history_records=history_records,
        )


class IngestionTransaction:
    """Restores a captured cross-store snapshot after an ingestion failure."""

    def __init__(
        self,
        *,
        snapshot: IngestionSnapshot,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        manifest_store: IndexManifestStore | None,
    ) -> None:
        self.snapshot = snapshot
        self.vector_store = vector_store
        self.bm25 = bm25
        self.integrity_store = integrity_store
        self.manifest_store = manifest_store

    def save_manifest(self, manifest: IndexManifest) -> None:
        if self.manifest_store is not None:
            self.manifest_store.upsert(manifest)

    def cleanup_stale(self, new_manifest: IndexManifest) -> None:
        new_vector_ids = set(new_manifest.vector_store_ids)
        stale_vector_ids = [
            record.chunk_id
            for record in self.snapshot.vector_records
            if record.chunk_id not in new_vector_ids
        ]
        new_bm25_ids = set(new_manifest.bm25_doc_ids)
        stale_bm25_ids = [
            record.chunk_id
            for record in self.snapshot.bm25_records
            if record.chunk_id not in new_bm25_ids
        ]

        self.vector_store.delete_by_ids(stale_vector_ids)
        self.bm25.delete_by_ids(stale_bm25_ids)
        for record in self.snapshot.history_records:
            if record.file_hash != new_manifest.content_hash:
                self.integrity_store.remove_record(record.file_hash)
        if self.manifest_store is not None:
            for manifest in self.snapshot.manifests:
                if manifest.document_id != new_manifest.document_id:
                    self.manifest_store.delete(manifest.document_id)

    def compensate(
        self,
        new_manifest: IndexManifest | None,
        new_ids: list[str],
        current_hash: str,
        new_manifest_id: str | None = None,
    ) -> list[CompensationStepResult]:
        results: list[CompensationStepResult] = []
        self._attempt(
            results,
            "delete_new_vectors",
            lambda: self.vector_store.delete_by_ids(new_ids),
        )
        self._attempt(
            results,
            "delete_new_bm25",
            lambda: self.bm25.delete_by_ids(new_ids),
        )
        self._attempt(
            results,
            "delete_new_manifest",
            lambda: (
                self.manifest_store.delete(
                    new_manifest.document_id if new_manifest is not None else new_manifest_id or ""
                )
                if self.manifest_store is not None and (new_manifest is not None or new_manifest_id)
                else None
            ),
        )
        self._attempt(
            results,
            "remove_current_history",
            lambda: self.integrity_store.remove_record(current_hash),
        )
        self._attempt(
            results,
            "restore_old_vectors",
            lambda: self.vector_store.upsert(self.snapshot.vector_records),
        )
        self._attempt(
            results,
            "restore_old_bm25",
            lambda: self.bm25.upsert(self.snapshot.bm25_records),
        )
        self._attempt(results, "restore_old_history", self._restore_history)
        self._attempt(results, "restore_old_manifests", self._restore_manifests)
        return results

    def _attempt(
        self,
        results: list[CompensationStepResult],
        name: str,
        action: Callable[[], object],
    ) -> None:
        try:
            action()
        except Exception as exc:
            results.append(
                CompensationStepResult(
                    name=name, succeeded=False, error=safe_exception_summary(exc)
                )
            )
        else:
            results.append(CompensationStepResult(name=name, succeeded=True))

    def _restore_history(self) -> None:
        for record in self.snapshot.history_records:
            self.integrity_store.restore_record(record)

    def _restore_manifests(self) -> None:
        if self.manifest_store is None:
            return
        for manifest in self.snapshot.manifests:
            self.manifest_store.upsert(manifest)


def _unique_ids(ids: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(ids))
