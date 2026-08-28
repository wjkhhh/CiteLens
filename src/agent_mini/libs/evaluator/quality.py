# 功能：定义与具体 provider 解耦的生成答案质量评估输入和抽象接口。
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class QualityEvaluationInput:
    query: str
    answer: str
    contexts: tuple[str, ...]


class BaseQualityEvaluator(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the stable provider identifier used in reports."""

    @abstractmethod
    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        """Evaluate one generated answer without changing retrieval metrics."""
