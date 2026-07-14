# 功能：验证阶段 C 摄取管线能完成切分、编码、索引、追踪和重复摄取跳过。
from __future__ import annotations

import json

from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.chroma import ChromaStore


def test_pipeline_ingests_pdf_into_dense_and_bm25_indexes_with_trace(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    loader = PdfLoader(converter=lambda _: "Alpha beta handbook\n\fGamma delta appendix")
    splitter = RecursiveSplitter(chunk_size=24, chunk_overlap=0)
    embedding = HashEmbedding(dimension=8)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    integrity_store = SQLiteFileIntegrityStore(tmp_path / "history.sqlite3")
    manifest_store = JsonIndexManifestStore(tmp_path / "manifests.json")
    trace_logger = JsonlTraceLogger(tmp_path / "traces.jsonl")
    pipeline = IngestionPipeline(
        loader=loader,
        splitter=splitter,
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=trace_logger,
    )

    result = pipeline.run(pdf_path, collection="manuals")

    assert not result.skipped
    assert result.document is not None
    assert len(result.chunk_ids) >= 2
    assert result.vector_count == len(result.chunk_ids)
    assert result.bm25_count == len(result.chunk_ids)
    assert integrity_store.should_skip(result.content_hash)
    manifest = manifest_store.get_by_source(str(pdf_path), "manuals")
    assert manifest is not None
    assert manifest.document_id == result.document.id
    assert manifest.content_hash == result.content_hash
    assert manifest.chunk_ids == result.chunk_ids
    assert manifest.vector_store_ids == result.chunk_ids
    assert manifest.bm25_doc_ids == result.chunk_ids

    stored_records = vector_store.get_by_ids(result.chunk_ids)
    assert len(stored_records) == len(result.chunk_ids)
    assert stored_records[0].metadata["source"] == str(pdf_path)
    assert stored_records[0].metadata["collection"] == "manuals"
    assert stored_records[0].metadata["chunk_index"] == 0
    assert stored_records[0].embedding_dim == 8

    bm25_results = bm25.query("alpha handbook", top_k=1)
    assert bm25_results
    assert bm25_results[0].chunk_id in result.chunk_ids
    assert bm25_results[0].sparse_score is not None

    trace_lines = (tmp_path / "traces.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(trace_lines) == 1
    trace = json.loads(trace_lines[0])
    assert trace["trace_type"] == "ingestion"
    assert {stage["stage"] for stage in trace["stages"]} >= {
        "load",
        "split",
        "embed",
        "vector_upsert",
        "bm25_upsert",
    }
    load_stage = next(stage for stage in trace["stages"] if stage["stage"] == "load")
    assert load_stage["details"]["parser"] == "injected-converter"
    assert load_stage["details"]["fallback_used"] is False
    assert load_stage["details"]["pdf_quality"]["acceptable"] is True

    skipped = pipeline.run(pdf_path, collection="manuals")
    assert skipped.skipped
    assert skipped.chunk_ids == []
    assert len((tmp_path / "traces.jsonl").read_text(encoding="utf-8").splitlines()) == 2
