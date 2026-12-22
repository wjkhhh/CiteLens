# 功能：容错读取 Dashboard 使用的 JSONL trace，隔离损坏行、按文件 stat 缓存并稳定排序。
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from pathlib import Path

from agent_mini.dashboard.models import TraceReadResult

_TRACE_CACHE_MAX_ENTRIES = 16
_TRACE_CACHE: OrderedDict[tuple[str, str | None, int, int], TraceReadResult] = OrderedDict()
_TRACE_CACHE_LOCK = threading.Lock()


def read_trace_jsonl(path: str | Path, *, trace_type: str | None = None) -> TraceReadResult:
    trace_path = Path(path)
    try:
        stat = trace_path.stat()
    except OSError:
        return TraceReadResult(records=(), missing=True)

    cache_key = (str(trace_path.resolve()), trace_type, stat.st_mtime_ns, stat.st_size)
    with _TRACE_CACHE_LOCK:
        cached = _TRACE_CACHE.get(cache_key)
        if cached is not None:
            _TRACE_CACHE.move_to_end(cache_key)
            return cached

    records: list[dict[str, object]] = []
    invalid_lines: list[int] = []
    with trace_path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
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
    result = TraceReadResult(
        records=tuple(records),
        invalid_lines=tuple(invalid_lines),
    )
    with _TRACE_CACHE_LOCK:
        _TRACE_CACHE[cache_key] = result
        _TRACE_CACHE.move_to_end(cache_key)
        while len(_TRACE_CACHE) > _TRACE_CACHE_MAX_ENTRIES:
            _TRACE_CACHE.popitem(last=False)
    return result
