# 功能：容错读取 Dashboard 使用的 JSONL trace，隔离损坏行并稳定排序。
from __future__ import annotations

import json
from pathlib import Path

from agent_mini.dashboard.models import TraceReadResult


def read_trace_jsonl(path: str | Path, *, trace_type: str | None = None) -> TraceReadResult:
    trace_path = Path(path)
    if not trace_path.exists():
        return TraceReadResult(records=(), missing=True)

    records: list[dict[str, object]] = []
    invalid_lines: list[int] = []
    for line_number, line in enumerate(
        trace_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            invalid_lines.append(line_number)
            continue
        if not isinstance(value, dict):
            invalid_lines.append(line_number)
            continue
        if trace_type is not None and value.get("trace_type") != trace_type:
            continue
        records.append(value)

    records.sort(key=lambda item: str(item.get("started_at", "")), reverse=True)
    return TraceReadResult(
        records=tuple(records),
        invalid_lines=tuple(invalid_lines),
    )
