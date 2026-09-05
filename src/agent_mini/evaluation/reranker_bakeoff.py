# 功能：捕获并严格加载固定检索候选，供多个 reranker 进行同口径离线 A/B。
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_mini.core.types import RetrievalResult
from agent_mini.evaluation.finance_calibration import FinanceCalibrationCase
from agent_mini.retrieval.candidate_selection import select_candidates

SNAPSHOT_SCHEMA = "agent-mini-reranker-snapshot-v1"


@dataclass(frozen=True)
class CandidateSnapshotCase:
    case: FinanceCalibrationCase
    candidates: list[RetrievalResult]


@dataclass(frozen=True)
class CandidateSnapshot:
    candidate_limit: int
    cases: list[CandidateSnapshotCase]
    created_at: str | None = None


def apply_candidate_selection(
    snapshot: CandidateSnapshot,
    *,
    profile: str,
    candidate_pool: int,
    rank_constant: int,
) -> CandidateSnapshot:
    """Return a new fixed snapshot with one local candidate-selection pass."""
    if candidate_pool < 1 or candidate_pool > snapshot.candidate_limit:
        raise ValueError("candidate_pool must be within the captured candidate limit.")
    return CandidateSnapshot(
        candidate_limit=candidate_pool,
        created_at=snapshot.created_at,
        cases=[
            CandidateSnapshotCase(
                case=item.case,
                candidates=select_candidates(
                    item.case.query,
                    list(item.candidates[:candidate_pool]),
                    profile=profile,
                    rank_constant=rank_constant,
                ).candidates,
            )
            for item in snapshot.cases
        ],
    )


def capture_candidate_snapshot(
    *,
    pipeline: Any,
    cases: list[FinanceCalibrationCase],
    candidate_limit: int,
) -> CandidateSnapshot:
    """Retrieve each calibration query exactly once and retain its ordered candidates."""
    if candidate_limit < 1:
        raise ValueError("candidate_limit must be greater than zero.")
    snapshot_cases = []
    for case in cases:
        response = pipeline.query(
            case.query,
            top_k=candidate_limit,
            collection=case.collection,
        )
        snapshot_cases.append(
            CandidateSnapshotCase(
                case=case,
                candidates=list(response.results[:candidate_limit]),
            )
        )
    snapshot = CandidateSnapshot(
        candidate_limit=candidate_limit,
        cases=snapshot_cases,
        created_at=datetime.now(UTC).isoformat(),
    )
    _validate_snapshot(snapshot)
    return snapshot


def write_candidate_snapshot(path: str | Path, snapshot: CandidateSnapshot) -> None:
    """Atomically write a versioned fixed-candidate JSONL snapshot."""
    _validate_snapshot(snapshot)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    header = {
        "schema": SNAPSHOT_SCHEMA,
        "candidate_limit": snapshot.candidate_limit,
        "created_at": snapshot.created_at or datetime.now(UTC).isoformat(),
    }
    lines = [json.dumps(header, ensure_ascii=False)]
    lines.extend(
        json.dumps(
            {
                "case": item.case.to_payload(),
                "candidates": [candidate.to_dict() for candidate in item.candidates],
            },
            ensure_ascii=False,
        )
        for item in snapshot.cases
    )
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(output)


def load_candidate_snapshot(path: str | Path) -> CandidateSnapshot:
    """Load and validate a fixed-candidate JSONL snapshot."""
    raw_lines = [line for line in Path(path).read_text(encoding="utf-8").splitlines() if line]
    if not raw_lines:
        raise ValueError("Candidate snapshot is empty.")
    header = _mapping(json.loads(raw_lines[0]), "snapshot header")
    if header.get("schema") != SNAPSHOT_SCHEMA:
        raise ValueError(f"Unsupported snapshot schema: {header.get('schema')!r}")
    candidate_limit = header.get("candidate_limit")
    if isinstance(candidate_limit, bool) or not isinstance(candidate_limit, int):
        raise ValueError("snapshot candidate_limit must be an integer.")
    cases: list[CandidateSnapshotCase] = []
    for line_number, raw_line in enumerate(raw_lines[1:], start=2):
        payload = _mapping(json.loads(raw_line), f"snapshot line {line_number}")
        raw_candidates = payload.get("candidates")
        if not isinstance(raw_candidates, list):
            raise ValueError(f"snapshot line {line_number} candidates must be a list.")
        raw_case = _mapping(payload.get("case"), f"snapshot line {line_number} case")
        cases.append(
            CandidateSnapshotCase(
                case=_calibration_case_from_payload(raw_case, line_number=line_number),
                candidates=[
                    _retrieval_result_from_payload(
                        _mapping(candidate, f"snapshot line {line_number} candidate")
                    )
                    for candidate in raw_candidates
                ],
            )
        )
    snapshot = CandidateSnapshot(
        candidate_limit=candidate_limit,
        cases=cases,
        created_at=str(header.get("created_at")) if header.get("created_at") else None,
    )
    _validate_snapshot(snapshot)
    return snapshot


def _validate_snapshot(snapshot: CandidateSnapshot) -> None:
    if snapshot.candidate_limit < 1:
        raise ValueError("candidate_limit must be greater than zero.")
    case_ids: set[str] = set()
    for item in snapshot.cases:
        if item.case.case_id in case_ids:
            raise ValueError(f"Duplicate calibration case_id: {item.case.case_id}")
        case_ids.add(item.case.case_id)
        if len(item.candidates) > snapshot.candidate_limit:
            raise ValueError(f"Candidate limit exceeded for case_id: {item.case.case_id}")
        chunk_ids = [candidate.chunk_id for candidate in item.candidates]
        if len(set(chunk_ids)) != len(chunk_ids):
            raise ValueError(f"Duplicate candidate chunk_id for case_id: {item.case.case_id}")


def _calibration_case_from_payload(
    payload: dict[str, Any],
    *,
    line_number: int,
) -> FinanceCalibrationCase:
    required_strings = ("case_id", "category", "query")
    for name in required_strings:
        if not isinstance(payload.get(name), str) or not payload[name].strip():
            raise ValueError(f"snapshot line {line_number} case {name} must be non-empty.")
    expected_answerable = payload.get("expected_answerable")
    if not isinstance(expected_answerable, bool):
        raise ValueError(f"snapshot line {line_number} expected_answerable must be boolean.")
    return FinanceCalibrationCase(
        case_id=payload["case_id"],
        category=payload["category"],
        query=payload["query"],
        expected_answerable=expected_answerable,
        collection=str(payload.get("collection") or "public-financebench"),
        expected_chunk_ids=_string_list(payload, "expected_chunk_ids", line_number),
        expected_sources=_string_list(payload, "expected_sources", line_number),
        expected_evidence_texts=_string_list(
            payload,
            "expected_evidence_texts",
            line_number,
        ),
        expected_pages=_int_list(payload, "expected_pages", line_number),
    )


def _retrieval_result_from_payload(payload: dict[str, Any]) -> RetrievalResult:
    chunk_id = payload.get("chunk_id")
    text = payload.get("text")
    metadata = payload.get("metadata")
    if not isinstance(chunk_id, str) or not chunk_id:
        raise ValueError("snapshot candidate chunk_id must be non-empty.")
    if not isinstance(text, str):
        raise ValueError("snapshot candidate text must be a string.")
    if not isinstance(metadata, dict):
        raise ValueError("snapshot candidate metadata must be a mapping.")
    return RetrievalResult(
        chunk_id=chunk_id,
        text=text,
        metadata=metadata,
        dense_score=_optional_float(payload.get("dense_score"), "dense_score"),
        sparse_score=_optional_float(payload.get("sparse_score"), "sparse_score"),
        fusion_score=_optional_float(payload.get("fusion_score"), "fusion_score"),
        rerank_score=_optional_float(payload.get("rerank_score"), "rerank_score"),
    )


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a mapping.")
    return value


def _string_list(payload: dict[str, Any], name: str, line_number: int) -> list[str]:
    value = payload.get(name, [])
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"snapshot line {line_number} {name} must be a string list.")
    return list(value)


def _int_list(payload: dict[str, Any], name: str, line_number: int) -> list[int]:
    value = payload.get(name, [])
    if not isinstance(value, list) or any(
        isinstance(item, bool) or not isinstance(item, int) for item in value
    ):
        raise ValueError(f"snapshot line {line_number} {name} must be an integer list.")
    return list(value)


def _optional_float(value: Any, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"snapshot candidate {name} must be numeric or null.")
    return float(value)
