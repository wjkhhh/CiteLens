# 功能：定义原始文件加载为规范化 Document 的抽象接口。
"""Loader abstraction for normalized documents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from agent_mini.core.types import Document


class BaseLoader(ABC):
    """Loads a source file into a normalized document."""

    @abstractmethod
    def load(self, path: str | Path, *, collection: str = "default") -> Document:
        """Return a normalized document for a source path."""
