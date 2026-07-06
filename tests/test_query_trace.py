# 功能：验证阶段 D 查询管线会写入 Query Trace JSONL。
from __future__ import annotations

import json

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.retrieval.pipeline import RetrievalPipeline


def test_retrieval_pipeline_writes_query_trace(tmp_path):
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    text = "Alpha handbook explains retrieval traces."
    record = ChunkRecord(
        chunk_id="chunk-alpha",
        text=text,
        metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
        embedding=embedding.embed_texts([text])[0],
        embedding_model=embedding.model_name,
        embedding_dim=16,
    )
    vector_store.upsert([record])
    bm25.upsert([record])
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.0,
        trace_logger=JsonlTraceLogger(tmp_path / "query_trace.jsonl"),
    )

    pipeline.query("alpha traces", top_k=1, collection="manuals")

    trace_lines = (tmp_path / "query_trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(trace_lines) == 1
    trace = json.loads(trace_lines[0])
    assert trace["trace_type"] == "query"
    assert {stage["stage"] for stage in trace["stages"]} >= {
        "dense_retrieve",
        "sparse_retrieve",
        "fusion",
        "no_answer",
    }
