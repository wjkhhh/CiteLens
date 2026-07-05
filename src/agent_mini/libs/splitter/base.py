# 功能：定义规范化文档切分为检索 Chunk 的抽象接口。
"""Splitter abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod

from agent_mini.core.types import Chunk, Document


class BaseSplitter(ABC):
    """Splits a normalized document into retrieval chunks."""

    @abstractmethod
    def split(self, document: Document) -> list[Chunk]:
        """Split a document into chunks."""
