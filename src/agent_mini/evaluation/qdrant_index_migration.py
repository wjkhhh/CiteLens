# 功能：只读克隆已有 Qdrant 向量并本地补写 pages、BM25 与 manifest。
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.external_config import validate_external_url
from agent_mini.libs.http import JsonHttpClient

_PAGE_MARKER_PATTERN = re.compile(r"<!--\s*page:\s*([^>]+?)\s*-->")


@dataclass(frozen=True)
class QdrantMigrationSummary:
    source_count: int
    target_count: int
    bm25_count: int
    manifest_count: int
    page_metadata_count: int


def pages_from_payload(metadata: dict[str, Any], text: str) -> list[str]:
    """Return stable unique page labels from metadata and legacy body markers."""
    values: list[Any] = []
    raw_pages = metadata.get("pages")
    if isinstance(raw_pages, list | tuple):
        values.extend(raw_pages)
    if metadata.get("page") is not None:
        values.append(metadata["page"])
    values.extend(_PAGE_MARKER_PATTERN.findall(text))
    pages: list[str] = []
    for value in values:
        normalized = str(value).strip()
        if normalized and normalized not in pages:
            pages.append(normalized)
    return pages


def migrate_qdrant_index(
    *,
    source_url: str,
    source_collection: str,
    target_store: Any,
    bm25: Any,
    manifest_store: Any,
    logical_collection: str,
    http: Any | None = None,
    batch_size: int = 64,
    timeout: int = 30,
) -> QdrantMigrationSummary:
    """Validate the full source, then clone it into empty stores with rollback."""
    if not source_collection:
        raise ValueError("source_collection is required.")
    if source_collection == target_store.collection:
        raise ValueError("Source and target Qdrant collections must differ.")
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero.")
    _require_empty_targets(target_store, bm25, manifest_store, timeout=timeout)

    base_url = validate_external_url(source_url, field_name="Qdrant source url").rstrip("/")
    client = http or JsonHttpClient()
    headers = {"api-key": target_store.api_key} if getattr(target_store, "api_key", "") else {}
    records, groups, page_metadata_count = _read_and_validate_source(
        client=client,
        base_url=base_url,
        source_collection=source_collection,
        headers=headers,
        vector_size=target_store.vector_size,
        batch_size=batch_size,
        timeout=timeout,
    )
    chunk_ids = [record.chunk_id for record in records]
    document_ids = list(groups)
    try:
        for start in range(0, len(records), batch_size):
            batch = records[start : start + batch_size]
            target_store.upsert(batch)
            bm25.upsert(batch)
        for document_id in sorted(groups):
            source, grouped_ids = groups[document_id]
            manifest_store.upsert(
                IndexManifest(
                    document_id=document_id,
                    collection=logical_collection,
                    source_path=source,
                    content_hash=document_id,
                    chunk_ids=grouped_ids,
                    vector_store_ids=list(grouped_ids),
                    bm25_doc_ids=list(grouped_ids),
                )
            )
        target_count = _store_count(target_store, timeout=timeout)
        bm25_count = _store_count(bm25, timeout=timeout)
        manifests = _manifest_list(manifest_store)
        if target_count != len(records) or bm25_count != len(records):
            raise RuntimeError("Persisted Qdrant and BM25 counts must match the source count.")
        if len(manifests) != len(groups):
            raise RuntimeError("Persisted manifest count must match the source documents.")
        persisted_ids = {chunk_id for manifest in manifests for chunk_id in manifest.chunk_ids}
        if persisted_ids != set(chunk_ids):
            raise RuntimeError("Persisted manifest chunk IDs must match the source chunk IDs.")
    except BaseException:
        _rollback(target_store, bm25, manifest_store, chunk_ids, document_ids)
        raise
    return QdrantMigrationSummary(
        source_count=len(records),
        target_count=target_count,
        bm25_count=bm25_count,
        manifest_count=len(manifests),
        page_metadata_count=page_metadata_count,
    )


def _read_and_validate_source(
    *,
    client: Any,
    base_url: str,
    source_collection: str,
    headers: dict[str, str],
    vector_size: int,
    batch_size: int,
    timeout: int,
) -> tuple[list[ChunkRecord], dict[str, tuple[str, list[str]]], int]:
    records: list[ChunkRecord] = []
    groups: dict[str, tuple[str, list[str]]] = {}
    seen_chunk_ids: set[str] = set()
    seen_offsets: set[str] = set()
    page_metadata_count = 0
    offset: Any | None = None
    while True:
        payload: dict[str, Any] = {
            "limit": batch_size,
            "with_payload": True,
            "with_vector": True,
        }
        if offset is not None:
            payload["offset"] = offset
        response = client.request_json(
            "POST",
            f"{base_url}/collections/{source_collection}/points/scroll",
            headers=headers,
            payload=payload,
            timeout=timeout,
        )
        result = response.get("result")
        if not isinstance(result, dict):
            raise ValueError("Qdrant scroll result must be a mapping.")
        points = result.get("points")
        if not isinstance(points, list):
            raise ValueError("Qdrant scroll points must be a list.")
        for point in points:
            record = _record_from_point(point, vector_size)
            if record.chunk_id in seen_chunk_ids:
                raise ValueError(f"Duplicate chunk_id in Qdrant source: {record.chunk_id}")
            seen_chunk_ids.add(record.chunk_id)
            pages = pages_from_payload(record.metadata, record.text)
            if pages:
                record.metadata["pages"] = pages
                page_metadata_count += 1
            document_id = str(record.metadata.get("document_id", "")).strip()
            source = str(
                record.metadata.get("source") or record.metadata.get("source_path") or ""
            ).strip()
            if not document_id or not source:
                raise ValueError("Qdrant payload must include document_id and source metadata.")
            existing = groups.get(document_id)
            if existing is not None and existing[0] != source:
                raise ValueError("One document_id cannot map to multiple sources.")
            groups.setdefault(document_id, (source, []))[1].append(record.chunk_id)
            records.append(record)
        next_offset = result.get("next_page_offset")
        if next_offset is None:
            break
        offset_key = repr(next_offset)
        if offset_key in seen_offsets:
            raise ValueError("Repeated Qdrant page offset.")
        seen_offsets.add(offset_key)
        offset = next_offset
    if not records:
        raise ValueError("Source Qdrant collection contains no points.")
    return records, groups, page_metadata_count


def _require_empty_targets(
    target_store: Any, bm25: Any, manifest_store: Any, *, timeout: int
) -> None:
    if _store_count(target_store, timeout=timeout) != 0:
        raise ValueError("Target Qdrant collection must be empty.")
    if _store_count(bm25, timeout=timeout) != 0:
        raise ValueError("Target BM25 index must be empty.")
    if _manifest_list(manifest_store):
        raise ValueError("Target manifest store must be empty.")


def _store_count(store: Any, *, timeout: int) -> int:
    count = getattr(store, "count", None)
    if callable(count):
        return int(count())
    records = getattr(store, "records", None)
    if isinstance(records, list):
        return len({record.chunk_id for record in records})
    if all(hasattr(store, name) for name in ("http", "url", "collection")):
        headers = {"api-key": store.api_key} if getattr(store, "api_key", "") else {}
        response = store.http.request_json(
            "POST",
            f"{store.url}/collections/{store.collection}/points/count",
            headers=headers,
            payload={"exact": True},
            timeout=timeout,
        )
        result = response.get("result")
        if isinstance(result, dict) and isinstance(result.get("count"), int):
            return result["count"]
    raise ValueError("Target store must expose a persisted count.")


def _manifest_list(store: Any) -> list[Any]:
    list_all = getattr(store, "list_all", None)
    if callable(list_all):
        return list(list_all())
    manifests = getattr(store, "manifests", None)
    if isinstance(manifests, list):
        return list(manifests)
    raise ValueError("Manifest store must expose persisted manifests.")


def _rollback(
    target_store: Any,
    bm25: Any,
    manifest_store: Any,
    chunk_ids: list[str],
    document_ids: list[str],
) -> None:
    for store in (target_store, bm25):
        try:
            store.delete_by_ids(chunk_ids)
        except Exception:
            pass
    for document_id in document_ids:
        try:
            manifest_store.delete(document_id)
        except Exception:
            pass


def _record_from_point(point: Any, vector_size: int) -> ChunkRecord:
    if not isinstance(point, dict):
        raise ValueError("Qdrant point must be a mapping.")
    payload = point.get("payload")
    vector = point.get("vector")
    if not isinstance(payload, dict):
        raise ValueError("Qdrant point payload must be a mapping.")
    if not isinstance(vector, list) or len(vector) != vector_size:
        raise ValueError("Qdrant point vector dimension does not match target vector size.")
    metadata = payload.get("metadata")
    sparse_terms = payload.get("sparse_terms", {})
    if not isinstance(metadata, dict) or not isinstance(sparse_terms, dict):
        raise ValueError("Qdrant payload metadata and sparse_terms must be mappings.")
    chunk_id = payload.get("chunk_id")
    text = payload.get("text")
    if not isinstance(chunk_id, str) or not chunk_id:
        raise ValueError("Qdrant payload chunk_id must be non-empty.")
    if not isinstance(text, str):
        raise ValueError("Qdrant payload text must be a string.")
    return ChunkRecord(
        chunk_id=chunk_id,
        text=text,
        index_text=payload.get("index_text"),
        metadata=dict(metadata),
        embedding=[float(value) for value in vector],
        embedding_model=(
            str(payload["embedding_model"]) if payload.get("embedding_model") else None
        ),
        embedding_dim=(int(payload["embedding_dim"]) if payload.get("embedding_dim") else None),
        sparse_terms={str(key): float(value) for key, value in sparse_terms.items()},
    )
