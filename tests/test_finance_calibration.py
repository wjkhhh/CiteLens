# 功能：验证财务校准集由真实正例、问法变体和困难负例确定性组成。
from __future__ import annotations

import json

import pytest

from agent_mini.evaluation.finance_calibration import (
    build_finance_calibration_cases,
    write_finance_calibration_jsonl,
)
from agent_mini.evaluation.golden import GoldenCase


def _source_cases() -> list[GoldenCase]:
    rows = [
        ("What is FY2018 capital expenditure for 3M?", "2018.pdf", [60]),
        ("What is year end FY2018 net PPNE for 3M?", "2018.pdf", [58]),
        ("Is 3M a capital-intensive business based on FY2022 data?", "2022.pdf", [48, 50, 52]),
        ("What drove operating margin change as of FY2022 for 3M?", "2022.pdf", [27]),
        ("Excluding M&A, which segment dragged down growth in 2022?", "2022.pdf", [25]),
    ]
    return [
        GoldenCase(
            query=query,
            expected_chunk_ids=[],
            expected_sources=[source],
            expected_answerable=True,
            collection="public-financebench",
            expected_evidence_texts=[f"evidence-{index}"],
            expected_pages=pages,
        )
        for index, (query, source, pages) in enumerate(rows)
    ]


def test_build_finance_calibration_cases_balances_real_paraphrase_and_negative_cases():
    cases = build_finance_calibration_cases(_source_cases())

    assert len(cases) == 20
    assert len({case.case_id for case in cases}) == 20
    assert sum(case.expected_answerable for case in cases) == 10
    assert [case.category for case in cases].count("positive_original") == 5
    assert [case.category for case in cases].count("positive_paraphrase") == 5
    assert len([case for case in cases if case.category.startswith("negative_")]) == 10


def test_positive_paraphrases_preserve_evidence_and_change_query():
    source_cases = _source_cases()
    cases = build_finance_calibration_cases(source_cases)

    paraphrases = [case for case in cases if case.category == "positive_paraphrase"]

    assert len(paraphrases) == len(source_cases)
    for source, paraphrase in zip(source_cases, paraphrases, strict=True):
        assert paraphrase.query != source.query
        assert paraphrase.expected_sources == source.expected_sources
        assert paraphrase.expected_evidence_texts == source.expected_evidence_texts
        assert paraphrase.expected_pages == source.expected_pages


def test_negative_cases_cannot_carry_positive_evidence():
    cases = build_finance_calibration_cases(_source_cases())

    negatives = [case for case in cases if not case.expected_answerable]

    assert len(negatives) == 10
    assert {case.category for case in negatives} == {
        "negative_wrong_year",
        "negative_wrong_metric",
        "negative_missing_report",
        "negative_fictitious_segment",
        "negative_wrong_scope",
    }
    assert all(case.expected_sources == [] for case in negatives)
    assert all(case.expected_evidence_texts == [] for case in negatives)
    assert all(case.expected_pages == [] for case in negatives)


def test_builder_rejects_missing_required_positive_metric():
    incomplete = _source_cases()[:-1]

    with pytest.raises(ValueError, match="five recognized FinanceBench positives"):
        build_finance_calibration_cases(incomplete)


def test_write_finance_calibration_jsonl_round_trips_payloads(tmp_path):
    output = tmp_path / "nested" / "calibration.jsonl"
    cases = build_finance_calibration_cases(_source_cases())

    write_finance_calibration_jsonl(output, cases)

    payloads = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(payloads) == 20
    assert payloads[0]["case_id"] == "finance-capex-original"
    assert payloads[0]["expected_evidence_texts"] == ["evidence-0"]
    assert payloads[-1]["expected_answerable"] is False
