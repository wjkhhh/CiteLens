# 功能：验证 Dashboard trace JSONL 的缺失、损坏行、过滤和确定性排序行为。
from __future__ import annotations

import json

from agent_mini.dashboard.models import OperationResult, TraceReadResult
from agent_mini.dashboard.trace_reader import read_trace_jsonl


def test_dashboard_result_models_are_json_serializable() -> None:
    operation = OperationResult(status="ok", message="done", payload={"count": 1})
    traces = TraceReadResult(records=({"trace_id": "one"},), invalid_lines=(2,))

    assert operation.to_dict() == {
        "status": "ok",
        "message": "done",
        "payload": {"count": 1},
    }
    assert traces.to_dict() == {
        "records": [{"trace_id": "one"}],
        "invalid_lines": [2],
        "missing": False,
    }


def test_trace_reader_reports_missing_and_empty_files(tmp_path) -> None:
    missing = read_trace_jsonl(tmp_path / "missing.jsonl")
    empty_path = tmp_path / "empty.jsonl"
    empty_path.write_text("\n", encoding="utf-8")
    empty = read_trace_jsonl(empty_path)

    assert missing == TraceReadResult(records=(), missing=True)
    assert empty == TraceReadResult(records=())


def test_trace_reader_skips_invalid_lines_filters_and_sorts_newest_first(tmp_path) -> None:
    path = tmp_path / "traces.jsonl"
    lines = [
        {"trace_id": "old", "trace_type": "query", "started_at": "2026-01-01T00:00:00Z"},
        "not-json",
        {"trace_id": "ingest", "trace_type": "ingestion", "started_at": "2026-03-01"},
        ["not", "an", "object"],
        {"trace_id": "new", "trace_type": "query", "started_at": "2026-02-01T00:00:00Z"},
    ]
    path.write_text(
        "\n".join(
            item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            for item in lines
        )
        + "\n",
        encoding="utf-8",
    )

    result = read_trace_jsonl(path, trace_type="query")

    assert [item["trace_id"] for item in result.records] == ["new", "old"]
    assert result.invalid_lines == (2, 4)
    assert result.missing is False
    assert "not-json" not in json.dumps(result.to_dict())


def test_trace_reader_uses_original_line_as_tie_breaker(tmp_path) -> None:
    path = tmp_path / "traces.jsonl"
    path.write_text(
        "\n".join(
            [
                json.dumps({"trace_id": "first", "started_at": "same"}),
                json.dumps({"trace_id": "second", "started_at": "same"}),
            ]
        ),
        encoding="utf-8",
    )

    result = read_trace_jsonl(path)

    assert [item["trace_id"] for item in result.records] == ["first", "second"]


def test_trace_reader_caches_unchanged_file_and_invalidates_on_append(tmp_path) -> None:
    path = tmp_path / "cached_traces.jsonl"
    path.write_text(
        json.dumps({"trace_id": "t1", "trace_type": "query", "started_at": "2026-01-01T00:00:00Z"})
        + "\n",
        encoding="utf-8",
    )

    first = read_trace_jsonl(path, trace_type="query")
    second = read_trace_jsonl(path, trace_type="query")
    assert first is second
    assert [item["trace_id"] for item in first.records] == ["t1"]

    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {"trace_id": "t2", "trace_type": "query", "started_at": "2026-02-01T00:00:00Z"}
            )
            + "\n"
        )

    third = read_trace_jsonl(path, trace_type="query")
    assert third is not first
    assert [item["trace_id"] for item in third.records] == ["t2", "t1"]
