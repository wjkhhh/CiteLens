# 功能：加载 golden JSONL，并运行阶段 D 轻量检索评估与指标汇总。
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_mini.libs.evaluator.lightweight import LightweightEvaluator
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput
from agent_mini.retrieval.pipeline import RetrievalPipeline


@dataclass(frozen=True)
class GoldenCase:
    query: str
    expected_chunk_ids: list[str]
    expected_sources: list[str]
    expected_answerable: bool
    collection: str | None = None
    expected_evidence_texts: list[str] = field(default_factory=list)
    expected_pages: list[int] = field(default_factory=list)


def load_golden_cases(path: str | Path) -> list[GoldenCase]:
    cases: list[GoldenCase] = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        payload = json.loads(line)
        cases.append(_case_from_payload(payload, line_number=line_number))
    return cases


def evaluate_golden(
    *,
    pipeline: RetrievalPipeline,
    cases: list[GoldenCase],
    top_k: int,
    quality_evaluator: BaseQualityEvaluator | None = None,
) -> dict[str, Any]:
    evaluator = LightweightEvaluator()
    case_metrics: list[dict[str, Any]] = []
    quality_cases: list[dict[str, Any]] = []
    successful_quality_metrics: list[dict[str, float | str]] = []
    quality_error_count = 0
    for case in cases:
        response = pipeline.query(case.query, top_k=top_k, collection=case.collection)
        case_metrics.append(
            evaluator.evaluate(
                query=case.query,
                results=response.results,
                expected_chunk_ids=case.expected_chunk_ids,
                expected_sources=case.expected_sources,
                expected_evidence_texts=case.expected_evidence_texts,
                expected_pages=case.expected_pages,
                expected_answerable=case.expected_answerable,
                answered=response.answerable,
            )
        )
        if quality_evaluator is None:
            continue
        if not response.answer:
            quality_cases.append(
                {
                    "query": case.query,
                    "status": "skip",
                    "reason": "answer_not_generated",
                }
            )
            continue
        quality_input = QualityEvaluationInput(
            query=response.query or case.query,
            answer=response.answer,
            contexts=tuple(result.text for result in response.results),
        )
        try:
            metrics = quality_evaluator.evaluate(quality_input)
        except Exception as exc:
            quality_error_count += 1
            quality_cases.append(
                {
                    "query": case.query,
                    "status": "error",
                    "error": exc.__class__.__name__,
                }
            )
            continue
        successful_quality_metrics.append(metrics)
        quality_cases.append({"query": case.query, "status": "ok", "metrics": metrics})

    summary: dict[str, Any] = {
        "case_count": len(cases),
        "averages": _average_numeric_metrics(case_metrics),
        "cases": case_metrics,
    }
    if quality_evaluator is not None:
        summary["quality"] = {
            "provider": quality_evaluator.provider_name,
            "status": _quality_status(
                success_count=len(successful_quality_metrics),
                error_count=quality_error_count,
            ),
            "averages": _average_numeric_metrics(successful_quality_metrics),
            "cases": quality_cases,
        }
    return summary


def _quality_status(*, success_count: int, error_count: int) -> str:
    if success_count == 0 and error_count == 0:
        return "skip"
    if success_count and error_count:
        return "partial_error"
    if error_count:
        return "error"
    return "ok"


def _case_from_payload(payload: dict[str, Any], *, line_number: int) -> GoldenCase:
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError(f"Golden case line {line_number} must include a non-empty query.")
    expected_chunk_ids = payload.get("expected_chunk_ids", [])
    expected_sources = payload.get("expected_sources", [])
    expected_evidence_texts = payload.get("expected_evidence_texts", [])
    expected_pages = payload.get("expected_pages", [])
    expected_answerable = payload.get("expected_answerable", True)
    if not isinstance(expected_chunk_ids, list):
        raise ValueError(f"Golden case line {line_number} expected_chunk_ids must be a list.")
    if not isinstance(expected_sources, list):
        raise ValueError(f"Golden case line {line_number} expected_sources must be a list.")
    if not isinstance(expected_evidence_texts, list):
        raise ValueError(f"Golden case line {line_number} expected_evidence_texts must be a list.")
    if not isinstance(expected_pages, list):
        raise ValueError(f"Golden case line {line_number} expected_pages must be a list.")
    if not isinstance(expected_answerable, bool):
        raise ValueError(f"Golden case line {line_number} expected_answerable must be boolean.")
    collection = payload.get("collection")
    return GoldenCase(
        query=query,
        expected_chunk_ids=[str(item) for item in expected_chunk_ids],
        expected_sources=[str(item) for item in expected_sources],
        expected_answerable=expected_answerable,
        collection=str(collection) if collection is not None else None,
        expected_evidence_texts=[str(item) for item in expected_evidence_texts],
        expected_pages=[int(item) for item in expected_pages],
    )


def _average_numeric_metrics(metrics: list[dict[str, Any]]) -> dict[str, float]:
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    for metric in metrics:
        for key, value in metric.items():
            if isinstance(value, int | float) and not isinstance(value, bool):
                totals[key] = totals.get(key, 0.0) + float(value)
                counts[key] = counts.get(key, 0) + 1
    return {key: totals[key] / counts[key] for key in sorted(totals)}
