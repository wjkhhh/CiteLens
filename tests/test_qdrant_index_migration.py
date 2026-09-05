# 功能：验证 Qdrant 索引克隆可本地补写跨页 metadata 并同步恢复 BM25/manifest。
from __future__ import annotations

import pytest

from agent_mini.evaluation.qdrant_index_migration import (
    migrate_qdrant_index,
    pages_from_payload,
)


def _point(chunk_id: str, *, page: str, text: str, document_id: str = "doc-1"):
    return {
        "id": f"point-{chunk_id}",
        "vector": [0.1, 0.2],
        "payload": {
            "chunk_id": chunk_id,
            "text": text,
            "index_text": None,
            "metadata": {
                "source": "report.pdf",
                "source_path": "report.pdf",
                "collection": "finance",
                "document_id": document_id,
                "page": page,
            },
            "embedding_model": "embedding-v1",
            "embedding_dim": 2,
            "sparse_terms": {},
        },
    }


class _Http:
    def __init__(self):
        self.calls = 0

    def request_json(self, method, url, *, headers, payload, timeout):
        del method, url, headers, timeout
        self.calls += 1
        if payload.get("offset") is None:
            return {
                "result": {
                    "points": [
                        _point("a", page="26", text="first <!-- page: 27 --> second"),
                    ],
                    "next_page_offset": "next",
                }
            }
        return {
            "result": {
                "points": [_point("b", page="28", text="third")],
                "next_page_offset": None,
            }
        }


class _Store:
    collection = "target"
    vector_size = 2

    def __init__(self):
        self.records = []

    def upsert(self, records):
        self.records.extend(records)
        return len(records)


class _Bm25(_Store):
    pass


class _ManifestStore:
    def __init__(self):
        self.manifests = []

    def upsert(self, manifest):
        self.manifests.append(manifest)
        return manifest


def test_pages_from_payload_merges_existing_page_and_markers_in_order():
    assert pages_from_payload(
        {"page": "26", "pages": ["25", "26"]},
        "first <!-- page: 27 --> second <!-- page: 28 -->",
    ) == ["25", "26", "27", "28"]


def test_migration_clones_vectors_and_rebuilds_bm25_and_manifest_without_embedding():
    target = _Store()
    bm25 = _Bm25()
    manifests = _ManifestStore()

    summary = migrate_qdrant_index(
        source_url="http://localhost:6333",
        source_collection="source",
        target_store=target,
        bm25=bm25,
        manifest_store=manifests,
        logical_collection="finance",
        http=_Http(),
        batch_size=1,
    )

    assert summary.source_count == 2
    assert summary.target_count == 2
    assert summary.bm25_count == 2
    assert summary.manifest_count == 1
    assert summary.page_metadata_count == 2
    assert target.records[0].embedding == [0.1, 0.2]
    assert target.records[0].metadata["pages"] == ["26", "27"]
    assert [record.chunk_id for record in bm25.records] == ["a", "b"]
    assert manifests.manifests[0].chunk_ids == ["a", "b"]


def test_migration_refuses_to_overwrite_source_collection():
    target = _Store()
    target.collection = "same"

    with pytest.raises(ValueError, match="must differ"):
        migrate_qdrant_index(
            source_url="http://localhost:6333",
            source_collection="same",
            target_store=target,
            bm25=_Bm25(),
            manifest_store=_ManifestStore(),
            logical_collection="finance",
            http=_Http(),
        )


def test_migration_rejects_vector_dimension_mismatch_before_writing():
    target = _Store()
    target.vector_size = 3

    with pytest.raises(ValueError, match="vector dimension"):
        migrate_qdrant_index(
            source_url="http://localhost:6333",
            source_collection="source",
            target_store=target,
            bm25=_Bm25(),
            manifest_store=_ManifestStore(),
            logical_collection="finance",
            http=_Http(),
        )

    assert target.records == []
