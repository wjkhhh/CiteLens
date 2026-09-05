# 功能：实现阶段 C Markdown 切分器，并保留检索所需 metadata。
"""Small dependency-free recursive splitter placeholder."""

from __future__ import annotations

import re

from agent_mini.core.types import Chunk, Document
from agent_mini.ingestion.image_captions import captions_for_chunk
from agent_mini.libs.splitter.base import BaseSplitter

_PAGE_MARKER_PATTERN = re.compile(r"<!--\s*page:\s*([^>]+?)\s*-->")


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
        page_markers = _page_markers(document.text)

        while start < len(document.text):
            end = min(start + self.chunk_size, len(document.text))
            chunk_text = document.text[start:end]
            metadata = dict(document.metadata)
            pages = _pages_for_chunk(page_markers, start=start, end=end)
            page = pages[0] if pages else metadata.get("page")
            metadata.update(
                {
                    "source": document.source,
                    "collection": document.collection,
                    "chunk_index": len(chunks),
                    "start_offset": start,
                    "end_offset": end,
                    "page": page,
                }
            )
            if pages:
                metadata["pages"] = pages
            if "image_captions" in metadata:
                metadata["image_captions"] = [
                    caption.to_dict() for caption in captions_for_chunk(metadata)
                ]
            chunks.append(
                Chunk(
                    id=f"{document.id}:{len(chunks)}",
                    document_id=document.id,
                    chunk_index=len(chunks),
                    text=chunk_text,
                    metadata=metadata,
                    start_offset=start,
                    end_offset=end,
                    chunker_version="recursive-placeholder-v1",
                )
            )
            if end == len(document.text):
                break
            start += step

        return chunks


def _page_markers(text: str) -> list[tuple[int, str]]:
    return [
        (match.start(), match.group(1).strip()) for match in _PAGE_MARKER_PATTERN.finditer(text)
    ]


def _page_for_offset(markers: list[tuple[int, str]], offset: int) -> str | None:
    page: str | None = None
    for marker_offset, marker_page in markers:
        if marker_offset > offset:
            break
        page = marker_page
    return page


def _pages_for_chunk(markers: list[tuple[int, str]], *, start: int, end: int) -> list[str]:
    pages: list[str] = []
    start_page = _page_for_offset(markers, start)
    if start_page is not None:
        pages.append(start_page)
    for marker_offset, marker_page in markers:
        if marker_offset >= end:
            break
        if marker_offset > start and marker_page not in pages:
            pages.append(marker_page)
    return pages
