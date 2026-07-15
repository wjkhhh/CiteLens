# 功能：捕获摄取前的跨存储快照，并在新版本成功写入后清理同源陈旧版本。
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import IngestionRecord, SQLiteFileIntegrityStore
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.vector_store.base import BaseVectorStore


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
        manifest_store: JsonIndexManifestStore,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
    ) -> IngestionSnapshot:
        manifests = manifest_store.list_by_source(str(source_path), collection)
        if not manifests:
            return cls()
        vector_ids = _unique_ids(
            record_id for manifest in manifests for record_id in manifest.vector_store_ids
        )
        bm25_ids = _unique_ids(
            record_id for manifest in manifests for record_id in manifest.bm25_doc_ids
        )
        history_records = [
            record
            for manifest in manifests
            if (record := integrity_store.get_record(manifest.content_hash)) is not None
        ]
        return cls(
            manifests=manifests,
            vector_records=vector_store.get_by_ids(vector_ids),
            bm25_records=bm25.get_by_ids(bm25_ids),
            history_records=history_records,
        )


class IngestionTransaction:
    """Cleans stale source versions after a replacement version is fully persisted."""

    def __init__(
        self,
        *,
        snapshot: IngestionSnapshot,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        manifest_store: JsonIndexManifestStore,
    ) -> None:
        self.snapshot = snapshot
        self.vector_store = vector_store
        self.bm25 = bm25
        self.integrity_store = integrity_store
        self.manifest_store = manifest_store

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
        for manifest in self.snapshot.manifests:
            if manifest.document_id != new_manifest.document_id:
                self.manifest_store.delete(manifest.document_id)


def _unique_ids(ids: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(ids))
