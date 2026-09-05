# 功能：从已下载 FinanceBench 正例生成确定性的财务正负校准 JSONL。
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from agent_mini.evaluation.golden import GoldenCase


@dataclass(frozen=True)
class FinanceCalibrationCase:
    case_id: str
    category: str
    query: str
    expected_answerable: bool
    collection: str = "public-financebench"
    expected_chunk_ids: list[str] = field(default_factory=list)
    expected_sources: list[str] = field(default_factory=list)
    expected_evidence_texts: list[str] = field(default_factory=list)
    expected_pages: list[int] = field(default_factory=list)

    def to_payload(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class _Metric:
    metric_id: str
    triggers: tuple[str, ...]
    paraphrase: str


_METRICS = (
    _Metric(
        "capex",
        ("capital expenditure",),
        "For 3M in FY2018, how much cash was spent on purchases of property, plant "
        "and equipment, in USD millions?",
    ),
    _Metric(
        "ppne",
        ("net ppne", "property, plant and equipment net"),
        "Using 3M's FY2018 balance sheet, report net property, plant and equipment in "
        "USD billions.",
    ),
    _Metric(
        "capital-intensity",
        ("capital-intensive", "capital intensive"),
        "Do 3M's FY2022 sales, assets and capital expenditure indicate a "
        "capital-intensive business?",
    ),
    _Metric(
        "operating-margin",
        ("operating margin",),
        "Which FY2022 cost items explain the year-over-year decline in 3M's operating margin?",
    ),
    _Metric(
        "organic-segment",
        ("exclude the impact of m&a", "excluding m&a", "excluding the impact of m&a"),
        "Which 3M business segment had negative organic sales growth in FY2022 after "
        "removing acquisitions and divestitures?",
    ),
)

_NEGATIVES = (
    ("future-capex", "negative_wrong_year", "What was 3M's FY2035 capital expenditure?"),
    ("future-ppne", "negative_wrong_year", "What was 3M's FY2035 net PP&E?"),
    (
        "carbon-adjusted-ppne",
        "negative_wrong_metric",
        "What was 3M's carbon-adjusted net PP&E for FY2022?",
    ),
    (
        "cashflow-ebitda",
        "negative_wrong_metric",
        "What FY2022 EBITDA did 3M report in its statement of cash flows?",
    ),
    (
        "q2-2023-quick-ratio",
        "negative_missing_report",
        "What was 3M's quick ratio at the end of Q2 FY2023?",
    ),
    (
        "q2-2023-debt-securities",
        "negative_missing_report",
        "Which 3M debt securities traded on a national exchange in Q2 FY2023?",
    ),
    (
        "quantum-segment",
        "negative_fictitious_segment",
        "What was the FY2022 organic sales growth of 3M's Quantum Computing segment?",
    ),
    (
        "aerospace-segment",
        "negative_fictitious_segment",
        "What operating income did 3M's standalone Aerospace segment report in FY2018?",
    ),
    (
        "monthly-margin",
        "negative_wrong_scope",
        "What operating margin did 3M report specifically for December 2022?",
    ),
    (
        "yen-capex",
        "negative_wrong_scope",
        "What was 3M's FY2018 capital expenditure in Japanese yen using the filing's "
        "reported exchange rate?",
    ),
)


def build_finance_calibration_cases(
    source_cases: list[GoldenCase],
) -> list[FinanceCalibrationCase]:
    """Build five originals, five paraphrases and ten hard negatives."""
    recognized: dict[str, GoldenCase] = {}
    for source in source_cases:
        lowered = source.query.casefold()
        matches = [
            metric for metric in _METRICS if any(item in lowered for item in metric.triggers)
        ]
        if len(matches) == 1 and matches[0].metric_id not in recognized:
            recognized[matches[0].metric_id] = source
    if set(recognized) != {metric.metric_id for metric in _METRICS}:
        raise ValueError("Finance calibration requires five recognized FinanceBench positives.")

    originals = [
        _from_golden(
            recognized[metric.metric_id],
            case_id=f"finance-{metric.metric_id}-original",
            category="positive_original",
        )
        for metric in _METRICS
    ]
    paraphrases = [
        _from_golden(
            recognized[metric.metric_id],
            case_id=f"finance-{metric.metric_id}-paraphrase",
            category="positive_paraphrase",
            query=metric.paraphrase,
        )
        for metric in _METRICS
    ]
    negatives = [
        FinanceCalibrationCase(
            case_id=f"finance-negative-{case_id}",
            category=category,
            query=query,
            expected_answerable=False,
        )
        for case_id, category, query in _NEGATIVES
    ]
    return [*originals, *paraphrases, *negatives]


def write_finance_calibration_jsonl(
    path: str | Path,
    cases: list[FinanceCalibrationCase],
) -> None:
    """Atomically write calibration cases as UTF-8 JSONL."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    content = "\n".join(json.dumps(case.to_payload(), ensure_ascii=False) for case in cases)
    temporary.write_text(f"{content}\n", encoding="utf-8")
    temporary.replace(output)


def _from_golden(
    source: GoldenCase,
    *,
    case_id: str,
    category: str,
    query: str | None = None,
) -> FinanceCalibrationCase:
    return FinanceCalibrationCase(
        case_id=case_id,
        category=category,
        query=query or source.query,
        expected_answerable=True,
        collection=source.collection or "public-financebench",
        expected_chunk_ids=list(source.expected_chunk_ids),
        expected_sources=list(source.expected_sources),
        expected_evidence_texts=list(source.expected_evidence_texts),
        expected_pages=list(source.expected_pages),
    )
