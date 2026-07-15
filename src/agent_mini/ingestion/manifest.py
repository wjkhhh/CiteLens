# 功能：持久化 IndexManifest，记录每次摄取写入的跨存储索引清单。
from __future__ import annotations

import json
from pathlib import Path

from agent_mini.core.types import IndexManifest


class JsonIndexManifestStore:
    """JSON-backed store for ingestion index manifests."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._manifests: dict[str, IndexManifest] = self._load()

    def upsert(self, manifest: IndexManifest) -> IndexManifest:
        self._manifests[manifest.document_id] = manifest
        self._persist()
        return manifest

    def get_by_document_id(self, document_id: str) -> IndexManifest | None:
        return self._manifests.get(document_id)

    def list_by_content_hash(self, content_hash: str) -> list[IndexManifest]:
        return sorted(
            (
                manifest
                for manifest in self._manifests.values()
                if manifest.content_hash == content_hash
            ),
            key=lambda manifest: manifest.document_id,
        )

    def list_by_source(self, source_path: str, collection: str) -> list[IndexManifest]:
        return sorted(
            (
                manifest
                for manifest in self._manifests.values()
                if manifest.source_path == source_path and manifest.collection == collection
            ),
            key=lambda manifest: manifest.document_id,
        )

    def get_by_source(self, source_path: str, collection: str) -> IndexManifest | None:
        matching = self.list_by_source(source_path, collection)
        return matching[0] if matching else None

    def list_all(self) -> list[IndexManifest]:
        return [self._manifests[key] for key in sorted(self._manifests)]

    def delete(self, document_id: str) -> bool:
        if document_id not in self._manifests:
            return False
        del self._manifests[document_id]
        self._persist()
        return True

    def _load(self) -> dict[str, IndexManifest]:
        if not self.path.exists():
            return {}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        manifests = raw.get("manifests", {})
        return {
            document_id: IndexManifest(
                document_id=str(payload["document_id"]),
                collection=str(payload["collection"]),
                source_path=str(payload["source_path"]),
                content_hash=str(payload["content_hash"]),
                chunk_ids=list(payload.get("chunk_ids", [])),
                vector_store_ids=list(payload.get("vector_store_ids", [])),
                bm25_doc_ids=list(payload.get("bm25_doc_ids", [])),
                image_ids=list(payload.get("image_ids", [])),
                created_at=str(payload["created_at"]),
            )
            for document_id, payload in manifests.items()
        }

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "manifests": {
                document_id: manifest.to_dict()
                for document_id, manifest in sorted(self._manifests.items())
            }
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
