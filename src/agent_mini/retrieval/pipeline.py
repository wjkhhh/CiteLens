# 功能：编排阶段 D/G 检索流程，输出引用、no-answer、可选 LLM 答案和 Query Trace。
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TypeVar

from agent_mini.core.types import Citation, RetrievalResult, TraceContext, TraceStage
from agent_mini.ingestion.image_captions import normalize_image_captions
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.reranker import (
    BaseReranker,
    NoneReranker,
    RerankerWarmingUpError,
)
from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.retrieval.candidate_selection import (
    minimum_candidate_pool,
    select_candidates,
)
from agent_mini.retrieval.fusion import reciprocal_rank_fusion
from agent_mini.retrieval.query_expansion import expand_query
from agent_mini.retrieval.retrievers import DenseRetriever, SparseRetriever

T = TypeVar("T")

ANSWER_SYSTEM_PROMPT = (
    "You are an answer synthesis layer for a local RAG system. "
    "Answer only from the provided context. If the context is insufficient, "
    "say that the knowledge hub does not contain enough information."
)


@dataclass(frozen=True)
class RetrievalResponse:
    query: str
    answerable: bool
    results: list[RetrievalResult]
    citations: list[Citation]
    no_answer_reason: str | None = None
    answer: str | None = None

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["results"] = [result.to_dict() for result in self.results]
        payload["citations"] = [citation.to_dict() for citation in self.citations]
        return payload


class RetrievalPipeline:
    """Runs dense + sparse retrieval, fuses results, and applies no-answer rules."""

    def __init__(
        self,
        *,
        embedding: BaseEmbedding,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        min_score: float = 0.2,
        min_rerank_score: float | None = None,
        min_sources: int = 1,
        citation_required: bool = True,
        candidate_multiplier: int = 3,
        rrf_rank_constant: int = 60,
        dense_weight: float = 0.7,
        sparse_weight: float = 0.3,
        query_expansion_profile: str = "none",
        query_expansion_collections: tuple[str, ...] = (),
        candidate_selection_profile: str = "none",
        candidate_selection_collections: tuple[str, ...] = (),
        reranker: BaseReranker | None = None,
        rerank_top_m: int = 8,
        reranker_fusion_rank_weight: float = 0.0,
        rerank_timeout_seconds: int = 20,
        rerank_failure_threshold: int = 2,
        rerank_cooldown_seconds: int = 60,
        trace_logger: JsonlTraceLogger | None = None,
        llm: BaseLLM | None = None,
        enable_answer_synthesis: bool = False,
    ) -> None:
        self.dense_retriever = DenseRetriever(embedding, vector_store)
        self.sparse_retriever = SparseRetriever(bm25)
        self.min_score = min_score
        self.min_rerank_score = min_rerank_score
        self.min_sources = min_sources
        if candidate_multiplier < 1:
            raise ValueError("candidate_multiplier must be greater than or equal to 1.")
        if rrf_rank_constant < 1:
            raise ValueError("rrf_rank_constant must be greater than or equal to 1.")
        if dense_weight < 0 or sparse_weight < 0 or dense_weight + sparse_weight <= 0:
            raise ValueError("Dense and sparse weights must be non-negative with a positive total.")
        normalized_query_expansion_profile = query_expansion_profile.strip().lower()
        if normalized_query_expansion_profile not in {"none", "finance"}:
            raise ValueError("query_expansion_profile must be 'none' or 'finance'.")
        normalized_candidate_selection_profile = candidate_selection_profile.strip().lower()
        minimum_candidate_pool(normalized_candidate_selection_profile)
        if rerank_top_m < 1:
            raise ValueError("rerank_top_m must be greater than or equal to 1.")
        if not 0.0 <= reranker_fusion_rank_weight <= 1.0:
            raise ValueError("reranker_fusion_rank_weight must be between zero and one.")
        if rerank_timeout_seconds < 1:
            raise ValueError("rerank_timeout_seconds must be greater than or equal to 1.")
        if rerank_failure_threshold < 1:
            raise ValueError("rerank_failure_threshold must be greater than or equal to 1.")
        if rerank_cooldown_seconds < 0:
            raise ValueError("rerank_cooldown_seconds must be greater than or equal to zero.")
        self.citation_required = citation_required
        self.candidate_multiplier = candidate_multiplier
        self.rrf_rank_constant = rrf_rank_constant
        self.fusion_weights = [dense_weight, sparse_weight]
        self.query_expansion_profile = normalized_query_expansion_profile
        self.query_expansion_collections = tuple(query_expansion_collections)
        self.candidate_selection_profile = normalized_candidate_selection_profile
        self.candidate_selection_collections = tuple(candidate_selection_collections)
        self.reranker = reranker or NoneReranker()
        self.rerank_top_m = rerank_top_m
        self.reranker_fusion_rank_weight = reranker_fusion_rank_weight
        self.rerank_timeout_seconds = rerank_timeout_seconds
        self.rerank_failure_threshold = rerank_failure_threshold
        self.rerank_cooldown_seconds = rerank_cooldown_seconds
        self._rerank_failure_count = 0
        self._rerank_circuit_open_until = 0.0
        self.trace_logger = trace_logger
        self.llm = llm
        self.enable_answer_synthesis = enable_answer_synthesis

    def query(
        self,
        query: str,
        *,
        top_k: int = 5,
        collection: str | None = None,
        source: str | None = None,
        stage_callback: Callable[[TraceStage], None] | None = None,
    ) -> RetrievalResponse:
        trace = (
            _ObservableTraceContext.start("query", on_stage=stage_callback)
            if stage_callback is not None
            else TraceContext.start("query")
        )
        filters_dict: dict[str, str] = {}
        if collection:
            filters_dict["collection"] = collection
        if source:
            filters_dict["source"] = source
        filters = filters_dict or None
        active_candidate_selection_profile = self._active_candidate_selection_profile(collection)
        candidate_top_k = max(
            top_k * self.candidate_multiplier,
            top_k,
            minimum_candidate_pool(active_candidate_selection_profile),
        )
        query_variants = self._query_variants(query, collection)
        try:
            dense_results = self._timed(
                trace,
                "dense_retrieve",
                self.dense_retriever.__class__.__name__,
                lambda: _retrieve_query_variants(
                    self.dense_retriever.retrieve,
                    query_variants,
                    top_k=candidate_top_k,
                    filters=filters,
                    rank_constant=self.rrf_rank_constant,
                ),
                details={
                    "requested_top_k": candidate_top_k,
                    "final_top_k": top_k,
                    "query_variant_count": len(query_variants),
                    "query_expansion_profile": self.query_expansion_profile,
                },
            )
            sparse_results = self._timed(
                trace,
                "sparse_retrieve",
                self.sparse_retriever.__class__.__name__,
                lambda: _retrieve_query_variants(
                    self.sparse_retriever.retrieve,
                    query_variants,
                    top_k=candidate_top_k,
                    filters=filters,
                    rank_constant=self.rrf_rank_constant,
                ),
                details={
                    "requested_top_k": candidate_top_k,
                    "final_top_k": top_k,
                    "query_variant_count": len(query_variants),
                    "query_expansion_profile": self.query_expansion_profile,
                },
            )
            fused_candidates = self._timed(
                trace,
                "fusion",
                "reciprocal_rank_fusion",
                lambda: reciprocal_rank_fusion(
                    [dense_results, sparse_results],
                    top_k=candidate_top_k,
                    rank_constant=self.rrf_rank_constant,
                    weights=self.fusion_weights,
                ),
                details=lambda fused_results: {
                    "candidate_top_k": candidate_top_k,
                    "rank_constant": self.rrf_rank_constant,
                    "weights": list(self.fusion_weights),
                    "rankings": _fusion_rankings(
                        dense_results, sparse_results, fused_results[:top_k]
                    ),
                    "candidate_rankings": _candidate_rankings(
                        dense_results, sparse_results, fused_results
                    ),
                },
            )
            candidate_selection = self._timed(
                trace,
                "candidate_selection",
                active_candidate_selection_profile,
                lambda: select_candidates(
                    query,
                    fused_candidates,
                    profile=active_candidate_selection_profile,
                    rank_constant=self.rrf_rank_constant,
                ),
                details=lambda selection: {
                    "profile": active_candidate_selection_profile,
                    "applied": selection.applied,
                    "reason": selection.reason,
                    "query_year": selection.query_year,
                    "input_count": len(fused_candidates),
                    "matched_count": selection.matched_count,
                    "minimum_pool": minimum_candidate_pool(active_candidate_selection_profile),
                    "rankings": selection.rankings,
                },
            )
            results = self._rerank_then_limit(
                query=query_variants[-1],
                candidates=candidate_selection.candidates,
                top_k=top_k,
                trace=trace,
            )
            citations = _citations_from_results(results) if self.citation_required else []
            dense_confidence_score = _best_dense_score(dense_results)
            rerank_confidence_score = _best_rerank_score(results)
            no_answer_reason = self._no_answer_reason(
                results,
                citations,
                dense_confidence_score,
                rerank_confidence_score,
            )
            trace.record_stage(
                "no_answer",
                method="thresholds",
                elapsed_ms=0.0,
                details={
                    "answerable": no_answer_reason is None,
                    "reason": no_answer_reason,
                    "min_score": self.min_score,
                    "confidence_score": dense_confidence_score,
                    "score_source": "dense",
                    "min_rerank_score": self.min_rerank_score,
                    "rerank_confidence_score": rerank_confidence_score,
                    "min_sources": self.min_sources,
                    "citation_required": self.citation_required,
                },
            )

            answer = self._maybe_synthesize_answer(
                query=query,
                results=results,
                citations=citations,
                no_answer_reason=no_answer_reason,
                trace=trace,
            )
            response = RetrievalResponse(
                query=query,
                answerable=no_answer_reason is None,
                results=results if no_answer_reason is None else [],
                citations=citations if no_answer_reason is None else [],
                no_answer_reason=no_answer_reason,
                answer=answer if no_answer_reason is None else None,
            )
            self._finish_trace(trace)
            return response
        except Exception as exc:
            trace.record_stage(
                "error",
                method=exc.__class__.__name__,
                elapsed_ms=0.0,
                details={"query": query, "collection": collection},
                error=str(exc),
            )
            self._finish_trace(trace)
            raise

    def _active_candidate_selection_profile(self, collection: str | None) -> str:
        if collection is None or collection not in self.candidate_selection_collections:
            return "none"
        return self.candidate_selection_profile

    def _query_variants(self, query: str, collection: str | None) -> list[str]:
        if collection is None or collection not in self.query_expansion_collections:
            return [query]
        return expand_query(query, profile=self.query_expansion_profile)

    def _rerank_then_limit(
        self,
        *,
        query: str,
        candidates: list[RetrievalResult],
        top_k: int,
        trace: TraceContext,
    ) -> list[RetrievalResult]:
        rerank_count = min(self.rerank_top_m, len(candidates))
        rerank_candidates = candidates[:rerank_count]
        remaining_cooldown = self._rerank_circuit_open_until - time.monotonic()
        if remaining_cooldown > 0:
            trace.record_stage(
                "rerank",
                method=self.reranker.__class__.__name__,
                elapsed_ms=0.0,
                details={
                    "input_count": rerank_count,
                    "rerank_top_m": self.rerank_top_m,
                    "timeout_seconds": self.rerank_timeout_seconds,
                    "fallback": True,
                    "fallback_method": "fusion",
                    "reason": "circuit_open",
                    "failure_count": self._rerank_failure_count,
                    "circuit_remaining_seconds": round(remaining_cooldown, 3),
                },
            )
            return candidates[:top_k]

        started = time.perf_counter()
        try:
            reranked = self.reranker.rerank(query, rerank_candidates, trace=trace)
            _validate_reranked_candidates(rerank_candidates, reranked)
            elapsed_ms = (time.perf_counter() - started) * 1000
            self._rerank_failure_count = 0
            self._rerank_circuit_open_until = 0.0
            final_reranked = _blend_reranked_candidates(
                rerank_candidates,
                reranked,
                fusion_rank_weight=self.reranker_fusion_rank_weight,
                rank_constant=self.rrf_rank_constant,
            )
            ordered_results = final_reranked + candidates[rerank_count:]
            details: dict[str, object] = {
                "input_count": rerank_count,
                "rerank_top_m": self.rerank_top_m,
                "ordering_method": (
                    "rank_blend" if self.reranker_fusion_rank_weight > 0 else "rerank"
                ),
                "fusion_rank_weight": self.reranker_fusion_rank_weight,
                "rerank_rank_weight": 1.0 - self.reranker_fusion_rank_weight,
                "timeout_seconds": self.rerank_timeout_seconds,
                "soft_timeout_exceeded": elapsed_ms > self.rerank_timeout_seconds * 1000,
                "fallback": False,
                "rankings": _rerank_rankings(
                    rerank_candidates,
                    reranked,
                    final_reranked,
                ),
            }
            if hasattr(self.reranker, "warmup_state"):
                details["warmup_state"] = self.reranker.warmup_state
            trace.record_stage(
                "rerank",
                method=self.reranker.__class__.__name__,
                elapsed_ms=elapsed_ms,
                details=details,
            )
            return ordered_results[:top_k]
        except RerankerWarmingUpError:
            trace.record_stage(
                "rerank",
                method=self.reranker.__class__.__name__,
                elapsed_ms=(time.perf_counter() - started) * 1000,
                details={
                    "input_count": rerank_count,
                    "rerank_top_m": self.rerank_top_m,
                    "timeout_seconds": self.rerank_timeout_seconds,
                    "fallback": True,
                    "fallback_method": "fusion",
                    "reason": "warming_up",
                    "warmup_state": getattr(self.reranker, "warmup_state", "warming"),
                },
            )
            return candidates[:top_k]
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000
            self._rerank_failure_count += 1
            circuit_opened = self._rerank_failure_count >= self.rerank_failure_threshold
            if circuit_opened:
                self._rerank_circuit_open_until = time.monotonic() + self.rerank_cooldown_seconds
            trace.record_stage(
                "rerank",
                method=self.reranker.__class__.__name__,
                elapsed_ms=elapsed_ms,
                details={
                    "input_count": rerank_count,
                    "rerank_top_m": self.rerank_top_m,
                    "timeout_seconds": self.rerank_timeout_seconds,
                    "fallback": True,
                    "fallback_method": "fusion",
                    "failure_count": self._rerank_failure_count,
                    "failure_threshold": self.rerank_failure_threshold,
                    "circuit_opened": circuit_opened,
                },
                error=str(exc),
            )
            return candidates[:top_k]

    def _no_answer_reason(
        self,
        results: list[RetrievalResult],
        citations: list[Citation],
        dense_confidence_score: float | None,
        rerank_confidence_score: float | None,
    ) -> str | None:
        if len(results) < self.min_sources:
            return "insufficient_sources"
        if dense_confidence_score is None or dense_confidence_score < self.min_score:
            return "low_score"
        if (
            self.min_rerank_score is not None
            and rerank_confidence_score is not None
            and rerank_confidence_score < self.min_rerank_score
        ):
            return "low_rerank_score"
        if self.citation_required and not citations:
            return "missing_citations"
        return None

    def _maybe_synthesize_answer(
        self,
        *,
        query: str,
        results: list[RetrievalResult],
        citations: list[Citation],
        no_answer_reason: str | None,
        trace: TraceContext,
    ) -> str | None:
        if not self.enable_answer_synthesis:
            return None
        if no_answer_reason is not None:
            trace.record_stage(
                "answer_synthesis",
                method="skipped",
                elapsed_ms=0.0,
                details={"generated": False, "reason": no_answer_reason},
            )
            return None
        if self.llm is None:
            trace.record_stage(
                "answer_synthesis",
                method="skipped",
                elapsed_ms=0.0,
                details={"generated": False, "reason": "llm_not_configured"},
            )
            return None

        started = time.perf_counter()
        try:
            prompt = _build_answer_prompt(query, results, citations)
            answer = self.llm.generate(prompt, system_prompt=ANSWER_SYSTEM_PROMPT).strip()
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000
            trace.record_stage(
                "answer_synthesis",
                method=self.llm.__class__.__name__,
                elapsed_ms=elapsed_ms,
                details={"generated": False, "reason": "llm_error"},
                error=str(exc),
            )
            return None

        elapsed_ms = (time.perf_counter() - started) * 1000
        generated = bool(answer)
        trace.record_stage(
            "answer_synthesis",
            method=self.llm.__class__.__name__,
            elapsed_ms=elapsed_ms,
            details={
                "generated": generated,
                "context_chunks": len(results),
                "citation_count": len(citations),
            },
        )
        return answer if generated else None

    def _timed(
        self,
        trace: TraceContext,
        stage: str,
        method: str,
        action: Callable[[], T],
        details: dict[str, object] | Callable[[T], dict[str, object]] | None = None,
    ) -> T:
        started = time.perf_counter()
        result = action()
        elapsed_ms = (time.perf_counter() - started) * 1000
        summary = _summarize(result)
        if details:
            summary.update(details(result) if callable(details) else details)
        trace.record_stage(stage, method=method, elapsed_ms=elapsed_ms, details=summary)
        return result

    def _finish_trace(self, trace: TraceContext) -> None:
        trace.finish()
        if self.trace_logger is not None:
            self.trace_logger.write(trace)


def _fusion_rankings(
    dense_results: list[RetrievalResult],
    sparse_results: list[RetrievalResult],
    fused_results: list[RetrievalResult],
) -> list[dict[str, int | str | None]]:
    dense_ranks = {result.chunk_id: rank for rank, result in enumerate(dense_results, start=1)}
    sparse_ranks = {result.chunk_id: rank for rank, result in enumerate(sparse_results, start=1)}
    return [
        {
            "chunk_id": result.chunk_id,
            "dense_rank": dense_ranks.get(result.chunk_id),
            "sparse_rank": sparse_ranks.get(result.chunk_id),
            "fusion_rank": rank,
        }
        for rank, result in enumerate(fused_results, start=1)
    ]


def _retrieve_query_variants(
    retrieve: Callable[..., list[RetrievalResult]],
    query_variants: list[str],
    *,
    top_k: int,
    filters: dict[str, object] | None,
    rank_constant: int,
) -> list[RetrievalResult]:
    result_lists = [
        retrieve(query_variant, top_k=top_k, filters=filters) for query_variant in query_variants
    ]
    if len(result_lists) == 1:
        return result_lists[0]
    return reciprocal_rank_fusion(
        result_lists,
        top_k=top_k,
        rank_constant=rank_constant,
    )


def _candidate_rankings(
    dense_results: list[RetrievalResult],
    sparse_results: list[RetrievalResult],
    fused_results: list[RetrievalResult],
) -> list[dict[str, int | str | None]]:
    dense_ranks = {result.chunk_id: rank for rank, result in enumerate(dense_results, start=1)}
    sparse_ranks = {result.chunk_id: rank for rank, result in enumerate(sparse_results, start=1)}
    fusion_ranks = {result.chunk_id: rank for rank, result in enumerate(fused_results, start=1)}
    candidate_ids = dict.fromkeys(
        [result.chunk_id for result in dense_results]
        + [result.chunk_id for result in sparse_results]
    )
    return [
        {
            "chunk_id": chunk_id,
            "dense_rank": dense_ranks.get(chunk_id),
            "sparse_rank": sparse_ranks.get(chunk_id),
            "fusion_rank": fusion_ranks.get(chunk_id),
        }
        for chunk_id in candidate_ids
    ]


def _validate_reranked_candidates(
    original: list[RetrievalResult], reranked: list[RetrievalResult]
) -> None:
    original_ids = [result.chunk_id for result in original]
    reranked_ids = [result.chunk_id for result in reranked]
    if len(reranked_ids) != len(original_ids) or set(reranked_ids) != set(original_ids):
        raise ValueError("Reranker must return every input candidate exactly once.")
    if len(set(reranked_ids)) != len(reranked_ids):
        raise ValueError("Reranker returned duplicate chunk_ids.")


def _blend_reranked_candidates(
    original: list[RetrievalResult],
    reranked: list[RetrievalResult],
    *,
    fusion_rank_weight: float,
    rank_constant: int,
) -> list[RetrievalResult]:
    if fusion_rank_weight <= 0.0:
        return reranked
    if fusion_rank_weight >= 1.0:
        reranked_by_id = {result.chunk_id: result for result in reranked}
        return [reranked_by_id[result.chunk_id] for result in original]

    rerank_rank_weight = 1.0 - fusion_rank_weight
    rerank_ranks = {result.chunk_id: rank for rank, result in enumerate(reranked, start=1)}
    reranked_by_id = {result.chunk_id: result for result in reranked}
    scored = [
        (
            fusion_rank_weight / (rank_constant + fusion_rank)
            + rerank_rank_weight / (rank_constant + rerank_ranks[result.chunk_id]),
            fusion_rank,
            reranked_by_id[result.chunk_id],
        )
        for fusion_rank, result in enumerate(original, start=1)
    ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [result for _, _, result in scored]


def _rerank_rankings(
    original: list[RetrievalResult],
    reranked: list[RetrievalResult],
    final: list[RetrievalResult],
) -> list[dict[str, int | float | str | None]]:
    fusion_ranks = {result.chunk_id: rank for rank, result in enumerate(original, start=1)}
    rerank_ranks = {result.chunk_id: rank for rank, result in enumerate(reranked, start=1)}
    return [
        {
            "chunk_id": result.chunk_id,
            "fusion_rank": fusion_ranks[result.chunk_id],
            "rerank_rank": rerank_ranks[result.chunk_id],
            "final_rank": rank,
            "rerank_score": result.rerank_score,
        }
        for rank, result in enumerate(final, start=1)
    ]


def _best_dense_score(results: list[RetrievalResult]) -> float | None:
    scores = [result.dense_score for result in results if result.dense_score is not None]
    return max(scores) if scores else None


def _best_rerank_score(results: list[RetrievalResult]) -> float | None:
    scores = [result.rerank_score for result in results if result.rerank_score is not None]
    return max(scores) if scores else None


def _citations_from_results(results: list[RetrievalResult]) -> list[Citation]:
    citations: list[Citation] = []
    for result in results:
        source = result.metadata.get("source") or result.metadata.get("source_path")
        if not source:
            continue
        try:
            image_captions = [
                caption.to_dict()
                for caption in normalize_image_captions(result.metadata.get("image_captions"))
            ]
        except ValueError:
            image_captions = []
        citations.append(
            Citation(
                source=str(source),
                chunk_id=result.chunk_id,
                page=result.metadata.get("page"),
                score=result.best_score,
                snippet=result.text[:240],
                image_captions=image_captions,
            )
        )
    return citations


def _build_answer_prompt(
    query: str,
    results: list[RetrievalResult],
    citations: list[Citation],
) -> str:
    citation_by_chunk = {citation.chunk_id: citation for citation in citations}
    context_blocks = []
    for index, result in enumerate(results, start=1):
        citation = citation_by_chunk.get(result.chunk_id)
        source = citation.source if citation else result.metadata.get("source", "unknown")
        page = citation.page if citation else result.metadata.get("page")
        location = f"{source} p.{page}" if page is not None else str(source)
        context_blocks.append(
            "\n".join(
                [
                    f"[{index}] chunk_id={result.chunk_id}",
                    f"source={location}",
                    result.text[:1200],
                ]
            )
        )
    context = "\n\n".join(context_blocks)
    return (
        "Question:\n"
        f"{query}\n\n"
        "Context chunks:\n"
        f"{context}\n\n"
        "Instructions:\n"
        "Answer in the same language as the question when possible. "
        "Use only the context chunks above. Keep the answer concise."
    )


def _summarize(value: object) -> dict[str, object]:
    if isinstance(value, list):
        return {"count": len(value)}
    return {}


class _ObservableTraceContext(TraceContext):
    """TraceContext subclass that notifies an optional listener on each recorded stage."""

    def __init__(
        self,
        *,
        trace_id: str,
        trace_type: str,
        started_at: str,
        on_stage: Callable[[TraceStage], None] | None = None,
    ) -> None:
        super().__init__(trace_id=trace_id, trace_type=trace_type, started_at=started_at)
        self._on_stage = on_stage

    @classmethod
    def start(
        cls,
        trace_type: str,
        trace_id: str | None = None,
        *,
        on_stage: Callable[[TraceStage], None] | None = None,
    ) -> _ObservableTraceContext:
        base = TraceContext.start(trace_type, trace_id=trace_id)
        return cls(
            trace_id=base.trace_id,
            trace_type=base.trace_type,
            started_at=base.started_at,
            on_stage=on_stage,
        )

    def record_stage(
        self,
        stage: str,
        *,
        method: str,
        elapsed_ms: float,
        details: dict[str, object] | None = None,
        error: str | None = None,
    ) -> None:
        super().record_stage(
            stage,
            method=method,
            elapsed_ms=elapsed_ms,
            details=details,
            error=error,
        )
        if self._on_stage is not None:
            self._on_stage(self.stages[-1])
