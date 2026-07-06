# 功能：提供摄取过程的 JSONL 追踪写入器，用于记录阶段 C ingest trace。
from __future__ import annotations

import json
from pathlib import Path

from agent_mini.core.types import TraceContext


class JsonlTraceLogger:
    """Append trace contexts to a JSONL file."""

    def __init__(self, log_path: str | Path = "logs/ingestion_trace.jsonl") -> None:
        self.log_path = Path(log_path)

    def write(self, trace: TraceContext) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(trace.to_dict(), ensure_ascii=False) + "\n")
