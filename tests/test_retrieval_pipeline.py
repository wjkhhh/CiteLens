# 功能：验证阶段 D/G 检索管线的 dense、sparse、RRF、citation、no-answer 和 LLM 合成行为。
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from agent_mini.core.types import ChunkRecord, Citation, ImageCaption, RetrievalResult
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.reranker import RerankerWarmingUpError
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
            metadata={
                "source": "guide.pdf",
                "page": "1",
                "collection": "manuals",
                "image_captions": [
                    ImageCaption("img-1", 1, "images/1.png", "检索流程图", "manual", 0.8).to_dict()
                ],
            },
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
    assert response.citations[0].image_captions[0]["image_id"] == "img-1"
    assert response.to_dict()["citations"][0]["image_captions"][0]["caption"] == "检索流程图"
    assert response.answer is None


def test_citation_omits_empty_image_captions_for_payload_compatibility() -> None:
    payload = Citation(source="guide.pdf", chunk_id="chunk-1").to_dict()

    assert "image_captions" not in payload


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


class FixedScoreReranker:
    def __init__(self, score: float) -> None:
        self.score = score

    def rerank(self, query, candidates, trace=None):
        del query, trace
        return [replace(candidate, rerank_score=self.score) for candidate in candidates]


def test_retrieval_pipeline_rejects_when_rerank_score_is_below_configured_threshold(
    tmp_path,
):
    """Dense 置信度偏高但 CrossEncoder 明确不相关时不应误答。"""
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.reranker = FixedScoreReranker(-4.29)
    pipeline.min_rerank_score = -3.0

    response = pipeline.query("unsupported medical dosage", top_k=1, collection="manuals")

    assert not response.answerable
    assert response.no_answer_reason == "low_rerank_score"


def test_retrieval_pipeline_does_not_apply_rerank_threshold_without_rerank_score(tmp_path):
    """未启用重排或发生 RRF fallback 时不能使用模型专属阈值。"""
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.min_rerank_score = -3.0

    response = pipeline.query("answerable without reranker", top_k=1, collection="manuals")

    assert response.answerable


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


def test_finance_candidate_selection_requests_minimum_pool_and_reorders(tmp_path):
    pipeline, dense, sparse = pipeline_with_fixed_retrievers(
        tmp_path,
        profile="finance_period",
        collections=("public-financebench",),
    )

    response = pipeline.query(
        "What was FY2018 net PP&E?", top_k=3, collection="public-financebench"
    )

    assert dense.requested_top_k == [15]
    assert sparse.requested_top_k == [15]
    assert response.results[0].metadata["source"] == "3M_2018_10K.pdf"
    trace = json.loads((tmp_path / "query_trace.jsonl").read_text(encoding="utf-8").splitlines()[0])
    selection = next(stage for stage in trace["stages"] if stage["stage"] == "candidate_selection")
    assert selection["details"]["applied"] is True
    assert selection["details"]["matched_count"] == 2


def test_candidate_selection_default_preserves_pool_size(tmp_path):
    pipeline, dense, sparse = pipeline_with_fixed_retrievers(tmp_path)

    pipeline.query("FY2018 net PP&E", top_k=3, collection="public-financebench")

    assert dense.requested_top_k == [9]
    assert sparse.requested_top_k == [9]


def test_candidate_selection_respects_collection_whitelist(tmp_path):
    pipeline, dense, sparse = pipeline_with_fixed_retrievers(
        tmp_path,
        profile="finance_period",
        collections=("public-financebench",),
    )

    pipeline.query("FY2018 net PP&E", top_k=3, collection="manuals")

    assert dense.requested_top_k == [9]
    assert sparse.requested_top_k == [9]


class FixedRetriever:
    def __init__(self, results: list[RetrievalResult]) -> None:
        self.results = results
        self.requested_top_k: list[int] = []

    def retrieve(self, query, *, top_k, filters=None):
        del query, filters
        self.requested_top_k.append(top_k)
        return self.results[:top_k]


def pipeline_with_fixed_retrievers(
    tmp_path, *, profile: str = "none", collections: tuple[str, ...] = ()
) -> tuple[RetrievalPipeline, FixedRetriever, FixedRetriever]:
    embedding = HashEmbedding(dimension=16)
    pipeline = RetrievalPipeline(
        embedding=embedding,
        vector_store=ChromaStore(tmp_path / "chroma"),
        bm25=BM25Indexer(tmp_path / "bm25"),
        min_score=0.0,
        min_sources=1,
        candidate_selection_profile=profile,
        candidate_selection_collections=collections,
        trace_logger=JsonlTraceLogger(tmp_path / "query_trace.jsonl"),
    )
    results = [
        RetrievalResult(
            chunk_id="2022",
            text="2022 net PP&E",
            metadata={"source": "3M_2022_10K.pdf", "collection": "public-financebench"},
            dense_score=0.9,
            sparse_score=0.8,
        ),
        RetrievalResult(
            chunk_id="2018-first",
            text="2018 net PP&E first",
            metadata={"source": "3M_2018_10K.pdf", "collection": "public-financebench"},
            dense_score=0.8,
            sparse_score=0.7,
        ),
        RetrievalResult(
            chunk_id="2018-second",
            text="2018 net PP&E second",
            metadata={"source": "3M_2018_10K.pdf", "collection": "public-financebench"},
            dense_score=0.7,
            sparse_score=0.6,
        ),
    ]
    dense = FixedRetriever(results)
    sparse = FixedRetriever(results)
    pipeline.dense_retriever = dense
    pipeline.sparse_retriever = sparse
    return pipeline, dense, sparse


def test_retrieval_pipeline_uses_finance_query_variants_only_for_configured_collection(tmp_path):
    """Finance 配置档只应在显式集合内补充同义检索式。"""
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.query_expansion_profile = "finance"
    pipeline.query_expansion_collections = ("public-financebench",)
    dense_queries: list[str] = []
    sparse_queries: list[str] = []

    def capture_dense(query, **kwargs):
        del kwargs
        dense_queries.append(query)
        return []

    def capture_sparse(query, **kwargs):
        del kwargs
        sparse_queries.append(query)
        return []

    pipeline.dense_retriever.retrieve = capture_dense
    pipeline.sparse_retriever.retrieve = capture_sparse

    query = "What was FY2018 capital expenditure for 3M?"
    pipeline.query(query, top_k=1, collection="public-financebench")
    pipeline.query(query, top_k=1, collection="manuals")

    assert dense_queries[0] == query
    assert "purchases of property, plant and equipment" in dense_queries[1].lower()
    assert dense_queries[2:] == [query]
    assert sparse_queries[0] == query
    assert "purchases of property, plant and equipment" in sparse_queries[1].lower()
    assert sparse_queries[2:] == [query]


def test_retrieval_pipeline_keeps_candidate_found_only_by_finance_variant(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.query_expansion_profile = "finance"
    pipeline.query_expansion_collections = ("public-financebench",)
    candidate = RetrievalResult(
        chunk_id="finance-evidence",
        text="Purchases of property, plant and equipment were reported.",
        metadata={"source": "finance.pdf", "collection": "public-financebench"},
        dense_score=0.8,
    )

    def dense_retrieve(query, **kwargs):
        del kwargs
        return [candidate] if "purchases of property" in query.lower() else []

    pipeline.dense_retriever.retrieve = dense_retrieve
    pipeline.sparse_retriever.retrieve = lambda *args, **kwargs: []

    response = pipeline.query(
        "What was capital expenditure?",
        top_k=1,
        collection="public-financebench",
    )

    assert [result.chunk_id for result in response.results] == ["finance-evidence"]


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


class ReverseReranker:
    def rerank(self, query, candidates, trace=None):
        return list(reversed(candidates))


class RecordingQueryReranker:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def rerank(self, query, candidates, trace=None):
        del trace
        self.queries.append(query)
        return list(candidates)


def test_retrieval_pipeline_reranks_with_finance_variant_only_in_configured_collection(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    reranker = RecordingQueryReranker()
    pipeline.reranker = reranker
    pipeline.query_expansion_profile = "finance"
    pipeline.query_expansion_collections = ("public-financebench",)
    query = "What drove operating margin change?"

    pipeline.query(query, top_k=1, collection="public-financebench")
    pipeline.query(query, top_k=1, collection="manuals")

    assert query in reranker.queries[0]
    assert "selling, general and administrative" in reranker.queries[0].lower()
    assert reranker.queries[1] == query


class ScoredReverseReranker:
    def rerank(self, query, candidates, trace=None):
        del query, trace
        return [
            replace(candidate, rerank_score=float(rank))
            for rank, candidate in enumerate(reversed(candidates), start=1)
        ]


class FailingReranker:
    def rerank(self, query, candidates, trace=None):
        raise RuntimeError("provider unavailable")


class WarmingReranker:
    warmup_state = "warming"

    def rerank(self, query, candidates, trace=None):
        raise RerankerWarmingUpError("warming")


def test_retrieval_pipeline_reranks_before_final_top_k(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8, candidate_multiplier=2)
    pipeline.reranker = ReverseReranker()
    pipeline.rerank_top_m = 3

    def dense_retrieve(*args, **kwargs):
        del args, kwargs
        return [
            RetrievalResult(
                chunk_id=chunk_id,
                text=f"{chunk_id} content",
                metadata={"source": f"{chunk_id}.pdf", "collection": "manuals"},
                dense_score=0.8 - index * 0.1,
            )
            for index, chunk_id in enumerate(["alpha", "beta", "gamma"])
        ]

    pipeline.dense_retriever.retrieve = dense_retrieve
    pipeline.sparse_retriever.retrieve = lambda *args, **kwargs: []

    response = pipeline.query("question", top_k=2, collection="manuals")

    assert [item.chunk_id for item in response.results] == ["gamma", "beta"]


def test_retrieval_pipeline_can_blend_fusion_and_reranker_ranks(tmp_path):
    trace_path = tmp_path / "query_trace.jsonl"
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8, candidate_multiplier=2)
    pipeline.reranker = ReverseReranker()
    pipeline.rerank_top_m = 3
    pipeline.reranker_fusion_rank_weight = 0.6
    pipeline.trace_logger = JsonlTraceLogger(trace_path)

    def dense_retrieve(*args, **kwargs):
        del args, kwargs
        return [
            RetrievalResult(
                chunk_id=chunk_id,
                text=f"{chunk_id} content",
                metadata={"source": f"{chunk_id}.pdf", "collection": "manuals"},
                dense_score=0.8 - index * 0.1,
            )
            for index, chunk_id in enumerate(["alpha", "beta", "gamma"])
        ]

    pipeline.dense_retriever.retrieve = dense_retrieve
    pipeline.sparse_retriever.retrieve = lambda *args, **kwargs: []

    response = pipeline.query("question", top_k=3, collection="manuals")

    assert [item.chunk_id for item in response.results] == ["alpha", "beta", "gamma"]
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    rerank_stage = next(stage for stage in trace["stages"] if stage["stage"] == "rerank")
    assert rerank_stage["details"]["ordering_method"] == "rank_blend"
    assert rerank_stage["details"]["fusion_rank_weight"] == 0.6
    assert [
        (item["chunk_id"], item["fusion_rank"], item["rerank_rank"], item["final_rank"])
        for item in rerank_stage["details"]["rankings"]
    ] == [
        ("alpha", 1, 3, 1),
        ("beta", 2, 2, 2),
        ("gamma", 3, 1, 3),
    ]


@pytest.mark.parametrize(
    ("weight", "expected_ids", "ordering_method"),
    [
        (0.0, ["gamma", "beta"], "rerank"),
        (0.5, ["alpha", "gamma"], "rank_blend"),
        (1.0, ["alpha", "beta"], "rank_blend"),
    ],
)
def test_retrieval_pipeline_blend_boundaries_preserve_scores_and_top_k(
    tmp_path, weight, expected_ids, ordering_method
):
    trace_path = tmp_path / f"query_trace_{weight}.jsonl"
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8, candidate_multiplier=2)
    pipeline.reranker = ScoredReverseReranker()
    pipeline.rerank_top_m = 3
    pipeline.reranker_fusion_rank_weight = weight
    pipeline.trace_logger = JsonlTraceLogger(trace_path)
    pipeline.dense_retriever.retrieve = lambda *args, **kwargs: [
        RetrievalResult(
            chunk_id=chunk_id,
            text=f"{chunk_id} content",
            metadata={"source": f"{chunk_id}.pdf", "collection": "manuals"},
            dense_score=0.8 - index * 0.1,
        )
        for index, chunk_id in enumerate(["alpha", "beta", "gamma"])
    ]
    pipeline.sparse_retriever.retrieve = lambda *args, **kwargs: []

    response = pipeline.query("question", top_k=2, collection="manuals")

    assert [item.chunk_id for item in response.results] == expected_ids
    assert len(response.results) == 2
    assert all(item.rerank_score is not None for item in response.results)
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    rerank_stage = next(stage for stage in trace["stages"] if stage["stage"] == "rerank")
    assert rerank_stage["details"]["ordering_method"] == ordering_method
    assert len(rerank_stage["details"]["rankings"]) == 3
    assert [item["final_rank"] for item in rerank_stage["details"]["rankings"]] == [1, 2, 3]
    assert all(item["rerank_score"] is not None for item in rerank_stage["details"]["rankings"])


@pytest.mark.parametrize("weight", [-0.1, 1.1])
def test_retrieval_pipeline_rejects_invalid_reranker_fusion_rank_weight(tmp_path, weight):
    with pytest.raises(
        ValueError,
        match="reranker_fusion_rank_weight must be between zero and one",
    ):
        RetrievalPipeline(
            embedding=HashEmbedding(dimension=16),
            vector_store=ChromaStore(tmp_path / "chroma"),
            bm25=BM25Indexer(tmp_path / "bm25"),
            reranker_fusion_rank_weight=weight,
        )


def test_retrieval_pipeline_falls_back_to_fusion_when_reranker_fails(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.reranker = FailingReranker()
    pipeline.rerank_top_m = 1

    response = pipeline.query("question", top_k=1, collection="manuals")

    assert [item.chunk_id for item in response.results] == ["candidate"]


def test_retrieval_pipeline_falls_back_while_warming_without_opening_circuit(tmp_path):
    trace_path = tmp_path / "query_trace.jsonl"
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    pipeline.reranker = WarmingReranker()
    pipeline.trace_logger = JsonlTraceLogger(trace_path)
    pipeline.rerank_failure_threshold = 1

    response = pipeline.query("question", top_k=1, collection="manuals")

    assert [item.chunk_id for item in response.results] == ["candidate"]
    assert pipeline._rerank_failure_count == 0
    rerank_stage = json.loads(trace_path.read_text(encoding="utf-8"))["stages"][-2]
    assert rerank_stage["details"]["reason"] == "warming_up"
    assert rerank_stage["details"]["warmup_state"] == "warming"


class CountingFailingReranker:
    def __init__(self) -> None:
        self.calls = 0

    def rerank(self, query, candidates, trace=None):
        self.calls += 1
        raise RuntimeError("provider unavailable")


def test_retrieval_pipeline_opens_rerank_circuit_after_configured_failures(tmp_path):
    pipeline = _pipeline_with_fixed_candidates(tmp_path, dense_score=0.8)
    reranker = CountingFailingReranker()
    pipeline.reranker = reranker
    pipeline.rerank_failure_threshold = 1
    pipeline.rerank_cooldown_seconds = 60

    pipeline.query("first", top_k=1, collection="manuals")
    pipeline.query("second", top_k=1, collection="manuals")

    assert reranker.calls == 1
