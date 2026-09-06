# 功能：验证财务期间候选选择的排序和安全回退。
from agent_mini.core.types import RetrievalResult
from agent_mini.retrieval.candidate_selection import minimum_candidate_pool, select_candidates


def candidate(chunk_id: str, source: str, sparse: float | None) -> RetrievalResult:
    return RetrievalResult(
        chunk_id=chunk_id,
        text=chunk_id,
        metadata={"source": source},
        sparse_score=sparse,
        fusion_score=0.01,
    )


def test_finance_period_prioritizes_matching_year_then_sparse_rank() -> None:
    original = [
        candidate("wrong-high", "3M_2022_10K.pdf", 100.0),
        candidate("right-low", "3M_2018_10K.pdf", 5.0),
        candidate("right-high", "3M_2018_10K.pdf", 20.0),
        candidate("wrong-low", "3M_2022_10K.pdf", 1.0),
    ]
    result = select_candidates(
        "What was FY2018 net PP&E?",
        original,
        profile="finance_period",
        rank_constant=60,
    )
    assert [item.chunk_id for item in result.candidates] == [
        "right-high",
        "right-low",
        "wrong-high",
        "wrong-low",
    ]
    assert result.applied is True
    assert result.query_year == "2018"
    assert result.matched_count == 2
    assert [item.chunk_id for item in original] == [
        "wrong-high",
        "right-low",
        "right-high",
        "wrong-low",
    ]


def test_finance_period_falls_back_for_unsafe_year_cases() -> None:
    original = [
        candidate("first", "3M_2018_10K.pdf", 1.0),
        candidate("second", "3M_2022_10K.pdf", 10.0),
    ]
    for query in (
        "What was net PP&E?",
        "Compare FY2018 with FY2022 net PP&E",
        "What was FY2035 net PP&E?",
    ):
        result = select_candidates(query, original, profile="finance_period", rank_constant=60)
        assert [item.chunk_id for item in result.candidates] == ["first", "second"]
        assert result.applied is False


def test_none_profile_is_identity_and_has_no_minimum_pool() -> None:
    original = [candidate("first", "3M_2018_10K.pdf", None)]
    result = select_candidates("FY2018", original, profile="none", rank_constant=60)
    assert result.candidates == original
    assert result.applied is False
    assert minimum_candidate_pool("none") == 0
    assert minimum_candidate_pool("finance_period") == 15
