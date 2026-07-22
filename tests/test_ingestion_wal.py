# 功能：验证摄取事务 WAL 在写入前持久化快照，并能恢复待处理事务信息。
from __future__ import annotations

import subprocess
import sys
import textwrap

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.transaction import IngestionSnapshot
from agent_mini.ingestion.wal import JsonlIngestionWal
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_wal_persists_snapshot_and_written_ids_before_commit(tmp_path):
    wal = JsonlIngestionWal(tmp_path / "ingestion.wal.jsonl")

    entry = wal.begin(
        source_path="guide.pdf",
        collection="manuals",
        content_hash="hash-1",
        snapshot=IngestionSnapshot(),
    )
    wal.record_new_ids(entry.transaction_id, ["chunk-1", "chunk-2"])

    pending = wal.pending_entries()

    assert len(pending) == 1
    assert pending[0].transaction_id == entry.transaction_id
    assert pending[0].source_path == "guide.pdf"
    assert pending[0].collection == "manuals"
    assert pending[0].new_ids == ["chunk-1", "chunk-2"]


def test_pipeline_recovers_uncommitted_wal_transaction(tmp_path):
    source_path = tmp_path / "guide.pdf"
    source_path.write_bytes(b"%PDF-1.4 recovery")
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    wal = JsonlIngestionWal(tmp_path / "ingestion.wal.jsonl")
    pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "recovery guide"),
        splitter=RecursiveSplitter(chunk_size=32, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        transaction_wal=wal,
    )
    record = ChunkRecord(
        chunk_id="interrupted:0",
        text="interrupted write",
        metadata={"source": str(source_path), "collection": "manuals"},
        embedding=[0.1] * 8,
        embedding_dim=8,
    )
    entry = wal.begin(
        source_path=str(source_path),
        collection="manuals",
        content_hash="interrupted-hash",
        snapshot=IngestionSnapshot(),
    )
    wal.record_new_ids(entry.transaction_id, [record.chunk_id])
    wal.record_new_manifest(entry.transaction_id, "interrupted-doc")
    vector_store.upsert([record])
    bm25.upsert([record])
    integrity_store.mark_processing(source_path, file_hash="interrupted-hash")
    manifest_store.upsert(
        IndexManifest(
            document_id="interrupted-doc",
            collection="manuals",
            source_path=str(source_path),
            content_hash="interrupted-hash",
            chunk_ids=[record.chunk_id],
            vector_store_ids=[record.chunk_id],
            bm25_doc_ids=[record.chunk_id],
        )
    )

    recovery = pipeline.recover_pending_transactions()

    assert [item.transaction_id for item in recovery] == [entry.transaction_id]
    assert vector_store.get_by_ids([record.chunk_id]) == []
    assert bm25.get_by_ids([record.chunk_id]) == []
    assert integrity_store.get_record("interrupted-hash") is None
    assert manifest_store.list_all() == []
    assert wal.pending_entries() == []


def test_pipeline_recovers_wal_after_forced_process_exit(tmp_path):
    source_path = tmp_path / "guide.pdf"
    source_path.write_bytes(b"%PDF-1.4 forced exit")
    child_code = textwrap.dedent(
        """
        import os
        import sys
        from pathlib import Path

        from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
        from agent_mini.ingestion.loaders.pdf import PdfLoader
        from agent_mini.ingestion.manifest import JsonIndexManifestStore
        from agent_mini.ingestion.pipeline import IngestionPipeline
        from agent_mini.ingestion.storage.bm25 import BM25Indexer
        from agent_mini.ingestion.wal import JsonlIngestionWal
        from agent_mini.libs.embedding.hash import HashEmbedding
        from agent_mini.libs.splitter.recursive import RecursiveSplitter
        from agent_mini.libs.vector_store.chroma import ChromaStore

        class ExitAfterManifestStore(JsonIndexManifestStore):
            def upsert(self, manifest):
                super().upsert(manifest)
                os._exit(86)

        root = Path(sys.argv[1])
        pipeline = IngestionPipeline(
            loader=PdfLoader(converter=lambda _: "forced exit recovery guide"),
            splitter=RecursiveSplitter(chunk_size=32, chunk_overlap=0),
            embedding=HashEmbedding(dimension=8),
            vector_store=ChromaStore(root / "chroma"),
            bm25=BM25Indexer(root / "bm25"),
            integrity_store=SQLiteFileIntegrityStore(root / "history.sqlite3"),
            manifest_store=ExitAfterManifestStore(root / "manifests.json"),
            transaction_wal=JsonlIngestionWal(root / "ingestion.wal.jsonl"),
        )
        pipeline.run(root / "guide.pdf", collection="manuals")
        """
    )

    crashed = subprocess.run(
        [sys.executable, "-c", child_code, str(tmp_path)],
        capture_output=True,
        check=False,
        text=True,
    )

    assert crashed.returncode == 86
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    wal = JsonlIngestionWal(tmp_path / "ingestion.wal.jsonl")
    pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _: "forced exit recovery guide"),
        splitter=RecursiveSplitter(chunk_size=32, chunk_overlap=0),
        embedding=HashEmbedding(dimension=8),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        transaction_wal=wal,
    )

    recovered = pipeline.recover_pending_transactions()

    assert len(recovered) == 1
    assert vector_store.get_by_ids(recovered[0].new_ids) == []
    assert bm25.get_by_ids(recovered[0].new_ids) == []
    assert integrity_store.get_record(recovered[0].content_hash) is None
    assert manifest_store.list_all() == []
    assert wal.pending_entries() == []
