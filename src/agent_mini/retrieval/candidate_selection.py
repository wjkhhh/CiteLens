# 功能：按财务期间和稀疏相关性安全重排 Fusion 候选，不删除任何结果。
from __future__ import annotations

import re
from dataclasses import dataclass

from agent_mini.core.types import RetrievalResult

_YEAR_PATTERN = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_MINIMUM_POOLS = {"none": 0, "finance_period": 15}


@dataclass(frozen=True)
class CandidateSelectionResult:
    candidates: list[RetrievalResult]
    applied: bool
    query_year: str | None
    matched_count: int
    reason: str | None
    rankings: list[dict[str, object]]


def minimum_candidate_pool(profile: str) -> int:
    return _MINIMUM_POOLS[_normalize_profile(profile)]


def select_candidates(query, candidates, *, profile, rank_constant):
    normalized = _normalize_profile(profile)
    if rank_constant < 1:
        raise ValueError("rank_constant must be greater than or equal to 1.")
    original = list(candidates)
    if normalized == "none":
        return _unchanged(original, "profile_disabled")
    years = tuple(dict.fromkeys(_YEAR_PATTERN.findall(query)))
    if len(years) != 1:
        reason = "query_year_missing" if not years else "query_year_ambiguous"
        return _unchanged(original, reason)
    year = years[0]
    matches = [_source_matches_year(item, year) for item in original]
    if not any(matches):
        return _unchanged(original, "source_year_unmatched", year)
    sparse_order = sorted(
        range(len(original)),
        key=lambda index: (
            original[index].sparse_score is None,
            -(original[index].sparse_score or 0.0),
            index,
        ),
    )
    sparse_ranks = {index: rank for rank, index in enumerate(sparse_order, 1)}
    selected_indexes = sorted(
        range(len(original)),
        key=lambda index: (
            -int(matches[index]),
            -(0.25 / (rank_constant + index + 1) + 0.75 / (rank_constant + sparse_ranks[index])),
            index,
        ),
    )
    selected_ranks = {index: rank for rank, index in enumerate(selected_indexes, 1)}
    return CandidateSelectionResult(
        candidates=[original[index] for index in selected_indexes],
        applied=True,
        query_year=year,
        matched_count=sum(matches),
        reason=None,
        rankings=[
            {
                "chunk_id": item.chunk_id,
                "fusion_rank": index + 1,
                "sparse_rank": sparse_ranks[index],
                "selected_rank": selected_ranks[index],
                "year_match": matches[index],
            }
            for index, item in enumerate(original)
        ],
    )


def _normalize_profile(profile: str) -> str:
    normalized = profile.strip().lower()
    if normalized not in _MINIMUM_POOLS:
        raise ValueError("candidate selection profile must be 'none' or 'finance_period'.")
    return normalized


def _source_matches_year(candidate: RetrievalResult, year: str) -> bool:
    source = str(candidate.metadata.get("source") or candidate.metadata.get("source_path") or "")
    return re.search(rf"(?<!\d){re.escape(year)}(?!\d)", source) is not None


def _unchanged(candidates, reason, query_year=None):
    return CandidateSelectionResult(list(candidates), False, query_year, 0, reason, [])
