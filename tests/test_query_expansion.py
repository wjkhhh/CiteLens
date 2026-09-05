# 功能：验证 Finance 查询扩展只补充从原问题可推导的财务同义词。
from __future__ import annotations

import pytest

from agent_mini.retrieval.query_expansion import expand_query


@pytest.mark.parametrize(
    ("query", "expected_alias"),
    [
        ("What is FY2018 net PPNE?", "property, plant and equipment net"),
        ("Is this a capital-intensive business?", "capital intensity"),
        ("What drove operating margin change?", "selling, general and administrative"),
        ("Which segment declined excluding M&A?", "organic sales"),
    ],
)
def test_finance_query_expansion_adds_metric_aliases(query, expected_alias):
    variants = expand_query(query, profile="finance")

    assert variants[0] == query
    assert len(variants) == 2
    assert expected_alias in variants[1].lower()


def test_finance_query_expansion_skips_unrelated_questions():
    query = "Where is the registered office?"

    assert expand_query(query, profile="finance") == [query]
