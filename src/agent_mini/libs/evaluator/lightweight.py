# 功能：实现无外部依赖的轻量检索评估指标。
"""Lightweight local retrieval metrics."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from agent_mini.core.types import RetrievalResult
from agent_mini.libs.evaluator.base import BaseEvaluator

_PAGE_MARKER_PATTERN = re.compile(r"<!--\s*page:\s*([^>]+?)\s*-->")


class LightweightEvaluator(BaseEvaluator):
    """Computes dependency-free retrieval metrics for golden test sets."""

    def evaluate(
        self,
        *,
        query: str,
        results: list[RetrievalResult],
        expected_chunk_ids: list[str] | None = None,
        expected_sources: list[str] | None = None,
        expected_evidence_texts: list[str] | None = None,
        expected_pages: list[int] | None = None,
        expected_answerable: bool | None = None,
        answered: bool | None = None,
    ) -> dict[str, Any]:
        rank = _first_matching_rank(
            results,
            expected_chunk_ids or [],
            expected_sources or [],
        )
        hit = 1.0 if rank is not None else 0.0
        mrr = 1.0 / rank if rank is not None else 0.0

        metrics: dict[str, Any] = {
            "query": query,
            "hit": hit,
            "rank": rank,
            "mrr": mrr,
            "result_count": len(results),
        }

        if expected_answerable is not None and answered is not None:
            metrics["expected_answerable"] = expected_answerable
            metrics["answered"] = answered
            metrics["no_answer_correct"] = 1.0 if expected_answerable == answered else 0.0

        if expected_sources:
            result_sources = {str(item.metadata.get("source", "")) for item in results}
            matched = len(set(expected_sources) & result_sources)
            metrics["source_coverage"] = matched / len(set(expected_sources))

        evidence_recall = _evidence_text_recall(results, expected_evidence_texts or [])
        if evidence_recall is not None:
            metrics["evidence_text_recall"] = evidence_recall

        if expected_pages:
            page_rank = _first_matching_page_rank(
                results,
                expected_pages,
                expected_sources or [],
            )
            metrics["page_hit"] = 1.0 if page_rank is not None else 0.0
            metrics["page_rank"] = page_rank
            metrics["page_mrr"] = 1.0 / page_rank if page_rank is not None else 0.0

        if results:
            metrics["top_chunk_id"] = results[0].chunk_id
            metrics["top_source"] = str(results[0].metadata.get("source", ""))
            metrics["top_score"] = results[0].best_score
        else:
            metrics["top_chunk_id"] = None
            metrics["top_source"] = None
            metrics["top_score"] = None

        return metrics


def _first_matching_rank(
    results: list[RetrievalResult],
    expected_chunk_ids: list[str],
    expected_sources: list[str],
) -> int | None:
    expected = set(expected_chunk_ids)
    expected_source_set = set(expected_sources)
    if not expected and not expected_source_set:
        return None

    for index, result in enumerate(results, start=1):
        if result.chunk_id in expected:
            return index
        if not expected and str(result.metadata.get("source", "")) in expected_source_set:
            return index
    return None


def _evidence_text_recall(
    results: list[RetrievalResult], expected_evidence_texts: list[str]
) -> float | None:
    expected_token_sets = [Counter(_tokens(text)) for text in expected_evidence_texts]
    expected_token_sets = [tokens for tokens in expected_token_sets if tokens]
    if not expected_token_sets:
        return None
    result_tokens = Counter(token for result in results for token in _tokens(result.text))
    recalls = [
        sum((expected & result_tokens).values()) / sum(expected.values())
        for expected in expected_token_sets
    ]
    return sum(recalls) / len(recalls)


def _first_matching_page_rank(
    results: list[RetrievalResult],
    expected_pages: list[int],
    expected_sources: list[str],
) -> int | None:
    expected = {page for page in expected_pages if page > 0}
    expected_source_set = set(expected_sources)
    if not expected:
        return None
    for index, result in enumerate(results, start=1):
        if (
            expected_source_set
            and str(result.metadata.get("source", "")) not in expected_source_set
        ):
            continue
        pages = _result_pages(result)
        if expected & pages:
            return index
    return None


def _result_pages(result: RetrievalResult) -> set[int]:
    raw_pages = result.metadata.get("pages")
    values = raw_pages if isinstance(raw_pages, list | tuple | set) else []
    pages = {_positive_page(value) for value in values}
    pages.add(_positive_page(result.metadata.get("page")))
    pages.update(_positive_page(value) for value in _PAGE_MARKER_PATTERN.findall(result.text))
    return {page for page in pages if page is not None}


def _positive_page(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        page = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return page if page > 0 else None


def _tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return re.findall(r"\w+", normalized)
