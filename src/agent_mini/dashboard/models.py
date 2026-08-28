# 功能：定义 Dashboard 操作和 trace 读取的可序列化结果模型。
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class OperationResult:
    status: Literal["ok", "skip", "error"]
    message: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "message": self.message,
            "payload": dict(self.payload),
        }


@dataclass(frozen=True)
class TraceReadResult:
    records: tuple[dict[str, Any], ...]
    invalid_lines: tuple[int, ...] = ()
    missing: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "records": [dict(record) for record in self.records],
            "invalid_lines": list(self.invalid_lines),
            "missing": self.missing,
        }
