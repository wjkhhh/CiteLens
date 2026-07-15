# 功能：验证 IndexManifest JSON 存储的写入、读取、查询和删除能力。
from __future__ import annotations

from agent_mini.core.types import IndexManifest
from agent_mini.ingestion.manifest import JsonIndexManifestStore


def test_manifest_store_persists_and_finds_by_source(tmp_path):
    store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest = IndexManifest(
        document_id="doc-1",
        collection="manuals",
        source_path="guide.pdf",
        content_hash="abc123",
        chunk_ids=["chunk-1", "chunk-2"],
        vector_store_ids=["chunk-1", "chunk-2"],
        bm25_doc_ids=["chunk-1", "chunk-2"],
    )

    store.upsert(manifest)
    reloaded = JsonIndexManifestStore(tmp_path / "manifests.json")

    assert reloaded.get_by_document_id("doc-1") == manifest
    assert reloaded.get_by_source("guide.pdf", "manuals") == manifest
    assert reloaded.list_all() == [manifest]


def test_manifest_store_lists_matching_source_sorted_by_document_id(tmp_path):
    store = JsonIndexManifestStore(tmp_path / "manifests.json")
    matching_later = IndexManifest(
        document_id="doc-2",
        collection="manuals",
        source_path="guide.pdf",
        content_hash="def456",
    )
    unrelated = IndexManifest(
        document_id="doc-3",
        collection="reference",
        source_path="guide.pdf",
        content_hash="ghi789",
    )
    matching_earlier = IndexManifest(
        document_id="doc-1",
        collection="manuals",
        source_path="guide.pdf",
        content_hash="abc123",
    )

    store.upsert(matching_later)
    store.upsert(unrelated)
    store.upsert(matching_earlier)

    matching = store.list_by_source("guide.pdf", "manuals")

    assert [manifest.document_id for manifest in matching] == ["doc-1", "doc-2"]
    assert store.get_by_source("guide.pdf", "manuals") == matching[0]


def test_manifest_store_lists_matching_content_hash_sorted_by_document_id(tmp_path):
    store = JsonIndexManifestStore(tmp_path / "manifests.json")
    matching_later = IndexManifest(
        document_id="doc-2",
        collection="manuals",
        source_path="guide.pdf",
        content_hash="shared-hash",
    )
    unrelated = IndexManifest(
        document_id="doc-3",
        collection="reference",
        source_path="guide.pdf",
        content_hash="other-hash",
    )
    matching_earlier = IndexManifest(
        document_id="doc-1",
        collection="archive",
        source_path="reference.pdf",
        content_hash="shared-hash",
    )

    store.upsert(matching_later)
    store.upsert(unrelated)
    store.upsert(matching_earlier)

    matching = store.list_by_content_hash("shared-hash")

    assert matching == [matching_earlier, matching_later]


def test_manifest_store_delete_removes_manifest(tmp_path):
    store = JsonIndexManifestStore(tmp_path / "manifests.json")
    manifest = IndexManifest(
        document_id="doc-1",
        collection="manuals",
        source_path="guide.pdf",
        content_hash="abc123",
        chunk_ids=["chunk-1"],
        vector_store_ids=["chunk-1"],
        bm25_doc_ids=["chunk-1"],
    )
    store.upsert(manifest)

    assert store.delete("doc-1") is True
    assert store.get_by_document_id("doc-1") is None
    assert store.delete("doc-1") is False
