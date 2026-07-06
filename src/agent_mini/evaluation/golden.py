# 功能：加载 golden JSONL，并运行阶段 D 轻量检索评估与指标汇总。
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_mini.libs.evaluator.lightweight import LightweightEvaluator
from agent_mini.retrieval.pipeline import RetrievalPipeline


@dataclass(frozen=True)
class GoldenCase:
    query: str
    expected_chunk_ids: list[str]
    expected_sources: list[str]
    expected_answerable: bool
    collection: str | None = None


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
) -> dict[str, Any]:
    evaluator = LightweightEvaluator()
    case_metrics: list[dict[str, Any]] = []
    for case in cases:
        response = pipeline.query(case.query, top_k=top_k, collection=case.collection)
        case_metrics.append(
            evaluator.evaluate(
                query=case.query,
                results=response.results,
                expected_chunk_ids=case.expected_chunk_ids,
                expected_sources=case.expected_sources,
                expected_answerable=case.expected_answerable,
                answered=response.answerable,
            )
        )

    return {
        "case_count": len(cases),
        "averages": _average_numeric_metrics(case_metrics),
        "cases": case_metrics,
    }


def _case_from_payload(payload: dict[str, Any], *, line_number: int) -> GoldenCase:
    query = payload.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError(f"Golden case line {line_number} must include a non-empty query.")
    expected_chunk_ids = payload.get("expected_chunk_ids", [])
    expected_sources = payload.get("expected_sources", [])
    expected_answerable = payload.get("expected_answerable", True)
    if not isinstance(expected_chunk_ids, list):
        raise ValueError(f"Golden case line {line_number} expected_chunk_ids must be a list.")
    if not isinstance(expected_sources, list):
        raise ValueError(f"Golden case line {line_number} expected_sources must be a list.")
    if not isinstance(expected_answerable, bool):
        raise ValueError(f"Golden case line {line_number} expected_answerable must be boolean.")
    collection = payload.get("collection")
    return GoldenCase(
        query=query,
        expected_chunk_ids=[str(item) for item in expected_chunk_ids],
        expected_sources=[str(item) for item in expected_sources],
        expected_answerable=expected_answerable,
        collection=str(collection) if collection is not None else None,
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
