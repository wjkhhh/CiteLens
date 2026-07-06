# 功能：编排阶段 D 本地检索流程，输出融合结果、引用、no-answer 判断和 Query Trace。
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TypeVar

from agent_mini.core.types import Citation, RetrievalResult, TraceContext
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.retrieval.fusion import reciprocal_rank_fusion
from agent_mini.retrieval.retrievers import DenseRetriever, SparseRetriever

T = TypeVar("T")


@dataclass(frozen=True)
class RetrievalResponse:
    query: str
    answerable: bool
    results: list[RetrievalResult]
    citations: list[Citation]
    no_answer_reason: str | None = None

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
        min_sources: int = 1,
        citation_required: bool = True,
        trace_logger: JsonlTraceLogger | None = None,
    ) -> None:
        self.dense_retriever = DenseRetriever(embedding, vector_store)
        self.sparse_retriever = SparseRetriever(bm25)
        self.min_score = min_score
        self.min_sources = min_sources
        self.citation_required = citation_required
        self.trace_logger = trace_logger

    def query(
        self,
        query: str,
        *,
        top_k: int = 5,
        collection: str | None = None,
    ) -> RetrievalResponse:
        trace = TraceContext.start("query")
        filters = {"collection": collection} if collection else None
        try:
            dense_results = self._timed(
                trace,
                "dense_retrieve",
                self.dense_retriever.__class__.__name__,
                lambda: self.dense_retriever.retrieve(query, top_k=top_k, filters=filters),
            )
            sparse_results = self._timed(
                trace,
                "sparse_retrieve",
                self.sparse_retriever.__class__.__name__,
                lambda: self.sparse_retriever.retrieve(query, top_k=top_k, filters=filters),
            )
            results = self._timed(
                trace,
                "fusion",
                "reciprocal_rank_fusion",
                lambda: reciprocal_rank_fusion([dense_results, sparse_results], top_k=top_k),
            )
            citations = _citations_from_results(results) if self.citation_required else []
            no_answer_reason = self._no_answer_reason(results, citations)
            trace.record_stage(
                "no_answer",
                method="thresholds",
                elapsed_ms=0.0,
                details={
                    "answerable": no_answer_reason is None,
                    "reason": no_answer_reason,
                    "min_score": self.min_score,
                    "min_sources": self.min_sources,
                    "citation_required": self.citation_required,
                },
            )

            response = RetrievalResponse(
                query=query,
                answerable=no_answer_reason is None,
                results=results if no_answer_reason is None else [],
                citations=citations if no_answer_reason is None else [],
                no_answer_reason=no_answer_reason,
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

    def _no_answer_reason(
        self,
        results: list[RetrievalResult],
        citations: list[Citation],
    ) -> str | None:
        if len(results) < self.min_sources:
            return "insufficient_sources"
        best_score = results[0].best_score
        if best_score is None or best_score < self.min_score:
            return "low_score"
        if self.citation_required and not citations:
            return "missing_citations"
        return None

    def _timed(
        self,
        trace: TraceContext,
        stage: str,
        method: str,
        action: Callable[[], T],
    ) -> T:
        started = time.perf_counter()
        result = action()
        elapsed_ms = (time.perf_counter() - started) * 1000
        trace.record_stage(stage, method=method, elapsed_ms=elapsed_ms, details=_summarize(result))
        return result

    def _finish_trace(self, trace: TraceContext) -> None:
        trace.finish()
        if self.trace_logger is not None:
            self.trace_logger.write(trace)


def _citations_from_results(results: list[RetrievalResult]) -> list[Citation]:
    citations: list[Citation] = []
    for result in results:
        source = result.metadata.get("source") or result.metadata.get("source_path")
        if not source:
            continue
        citations.append(
            Citation(
                source=str(source),
                chunk_id=result.chunk_id,
                page=result.metadata.get("page"),
                score=result.best_score,
                snippet=result.text[:240],
            )
        )
    return citations


def _summarize(value: object) -> dict[str, object]:
    if isinstance(value, list):
        return {"count": len(value)}
    return {}
