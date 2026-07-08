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
