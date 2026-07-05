# 功能：实现阶段 B 使用的无外部依赖递归切分器占位实现。
"""Small dependency-free recursive splitter placeholder."""

from __future__ import annotations

from agent_mini.core.types import Chunk, Document
from agent_mini.libs.splitter.base import BaseSplitter


class RecursiveSplitter(BaseSplitter):
    """Naive recursive splitter used until the LangChain-backed splitter is added."""

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 100) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, document: Document) -> list[Chunk]:
        if not document.text:
            return []

        chunks: list[Chunk] = []
        start = 0
        step = self.chunk_size - self.chunk_overlap

        while start < len(document.text):
            end = min(start + self.chunk_size, len(document.text))
            chunk_text = document.text[start:end]
            chunks.append(
                Chunk(
                    id=f"{document.id}:{len(chunks)}",
                    document_id=document.id,
                    chunk_index=len(chunks),
                    text=chunk_text,
                    metadata=dict(document.metadata),
                    start_offset=start,
                    end_offset=end,
                    chunker_version="recursive-placeholder-v1",
                )
            )
            if end == len(document.text):
                break
            start += step

        return chunks
