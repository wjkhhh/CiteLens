# 功能：验证阶段 D/G 检索管线的 dense、sparse、RRF、citation、no-answer 和 LLM 合成行为。
from __future__ import annotations

from agent_mini.core.types import ChunkRecord, RetrievalResult
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.retrieval.pipeline import RetrievalPipeline


class RecordingLLM:
    def __init__(self, answer: str = "Alpha retrieval is explained in the handbook.") -> None:
        self.answer = answer
        self.calls: list[dict[str, str | None]] = []

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt})
        return self.answer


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
    assert response.answer is None


def test_retrieval_pipeline_generates_answer_when_llm_synthesis_is_enabled(tmp_path):
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    text = "Alpha handbook explains retrieval pipelines."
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
    llm = RecordingLLM()
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.0,
        min_sources=1,
        llm=llm,
        enable_answer_synthesis=True,
    )

    response = pipeline.query("alpha retrieval", top_k=1, collection="manuals")

    assert response.answer == "Alpha retrieval is explained in the handbook."
    assert response.answerable
    assert len(llm.calls) == 1
    assert "Alpha handbook explains retrieval pipelines." in llm.calls[0]["prompt"]
    assert "chunk-alpha" in llm.calls[0]["prompt"]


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

    assert response.answer is None
    assert not response.answerable
    assert response.no_answer_reason == "insufficient_sources"
    assert response.results == []
    assert response.citations == []


def test_retrieval_pipeline_does_not_call_llm_for_no_answer(tmp_path):
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    llm = RecordingLLM()
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.9,
        min_sources=1,
        llm=llm,
        enable_answer_synthesis=True,
    )

    response = pipeline.query("missing topic", top_k=3, collection="manuals")

    assert response.answer is None
    assert not response.answerable
    assert llm.calls == []


def test_retrieval_pipeline_uses_dense_confidence_not_rrf_score_for_no_answer(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.6)

    response = pipeline.query("answerable query", top_k=1, collection="manuals")

    assert response.answerable
    assert response.results[0].fusion_score is not None
    assert response.results[0].fusion_score < 0.1


def test_retrieval_pipeline_rejects_when_dense_confidence_is_below_threshold(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.4)

    response = pipeline.query("unsupported query", top_k=1, collection="manuals")

    assert not response.answerable
    assert response.no_answer_reason == "low_score"


def test_retrieval_pipeline_uses_expanded_candidate_pool_before_fusion(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8, candidate_multiplier=3)
    requested_top_ks: list[int] = []

    def capture_dense(*args, **kwargs):
        del args
        requested_top_ks.append(kwargs["top_k"])
        return []

    def capture_sparse(*args, **kwargs):
        del args
        requested_top_ks.append(kwargs["top_k"])
        return []

    pipeline.dense_retriever.retrieve = capture_dense
    pipeline.sparse_retriever.retrieve = capture_sparse

    pipeline.query("candidate pool", top_k=2, collection="manuals")

    assert requested_top_ks == [6, 6]


def _pipeline_with_fixed_candidates(
    tmp_path, *, dense_score: float, candidate_multiplier: int = 1
) -> RetrievalPipeline:
    embedding = HashEmbedding(dimension=16)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    candidate = ChunkRecord(
        chunk_id="candidate",
        text="Candidate content.",
        metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
        embedding=[0.0] * 16,
        embedding_model=embedding.model_name,
        embedding_dim=16,
    )
    vector_store.upsert([candidate])
    bm25.upsert([candidate])
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=vector_store,
        bm25=bm25,
        min_score=0.5,
        min_sources=1,
        candidate_multiplier=candidate_multiplier,
    )

    def dense_retrieve(*args, **kwargs):
        del args, kwargs
        return [
            RetrievalResult(
                chunk_id="candidate",
                text="Candidate content.",
                metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
                dense_score=dense_score,
            )
        ]

    def sparse_retrieve(*args, **kwargs):
        del args, kwargs
        return []

    pipeline.dense_retriever.retrieve = dense_retrieve
    pipeline.sparse_retriever.retrieve = sparse_retrieve
    return pipeline
