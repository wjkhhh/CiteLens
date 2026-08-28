# 功能：导出本地 Dashboard 的结果模型与容错 trace 读取入口。
"""Local single-user dashboard helpers."""

from agent_mini.dashboard.models import OperationResult, TraceReadResult
from agent_mini.dashboard.trace_reader import read_trace_jsonl

__all__ = ["OperationResult", "TraceReadResult", "read_trace_jsonl"]
