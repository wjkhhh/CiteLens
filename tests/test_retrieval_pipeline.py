# 功能：验证阶段 D 检索管线的 dense、sparse、RRF、citation 和 no-answer 行为。
from __future__ import annotations

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.retrieval.pipeline import RetrievalPipeline


def test_retrieval_pipeline_fuses_dense_and_sparse_results_with_citations(tmp_path):
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    texts = [
        "Alpha handbook explains retrieval pipelines.",
        "Gamma appendix describes unrelated deployment notes.",
    ]
    vectors = embedding.embed_texts(texts)
    records = [
        ChunkRecord(
            chunk_id="chunk-alpha",
            text=texts[0],
            metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
            embedding=vectors[0],
            embedding_model=embedding.model_name,
            embedding_dim=16,
        ),
        ChunkRecord(
            chunk_id="chunk-gamma",
            text=texts[1],
            metadata={"source": "guide.pdf", "page": "2", "collection": "manuals"},
            embedding=vectors[1],
            embedding_model=embedding.model_name,
            embedding_dim=16,
        ),
    ]
    vector_store.upsert(records)
    bm25.upsert(records)
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.0,
        min_sources=1,
    )

    response = pipeline.query("alpha retrieval", top_k=2, collection="manuals")

    assert response.answerable
    assert response.results
    assert response.results[0].chunk_id == "chunk-alpha"
    assert response.results[0].fusion_score is not None
    assert response.citations[0].source == "guide.pdf"
    assert response.citations[0].page == "1"


def test_retrieval_pipeline_returns_no_answer_when_thresholds_are_not_met(tmp_path):
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.9,
        min_sources=1,
    )

    response = pipeline.query("missing topic", top_k=3, collection="manuals")

    assert not response.answerable
    assert response.no_answer_reason == "insufficient_sources"
    assert response.results == []
    assert response.citations == []
