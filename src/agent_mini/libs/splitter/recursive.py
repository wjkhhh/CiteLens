# 功能：实现结构感知递归切分器，优先按页码、标题、段落与句界切分并保留精确偏移。
"""Structure-aware dependency-free recursive text splitter."""

from __future__ import annotations

import re

from agent_mini.core.types import Chunk, Document
from agent_mini.ingestion.image_captions import captions_for_chunk
from agent_mini.libs.splitter.base import BaseSplitter

_PAGE_MARKER_PATTERN = re.compile(r"<!--\s*page:\s*([^>]+?)\s*-->")
_HEADING_BOUNDARY_PATTERN = re.compile(r"\n(?=#{1,6}\s)")
_PARAGRAPH_BREAK_PATTERN = re.compile(r"\n\s*\n")
_SENTENCE_END_PATTERN = re.compile(r"[。！？；]|[.!?;](?=\s)")
_CLAUSE_BREAK_PATTERN = re.compile(r"[，、]|,(?=\s)|[ \t]+")
_OVERLAP_SNAP_PATTERN = re.compile(r"(?:\n+|[。！？；][ \t]*|[.!?;][ \t]+|[ \t]+)")

DEFAULT_CHUNK_SIZE = 1000
DEFAULT_CHUNK_OVERLAP = 100
CHUNKER_VERSION = "recursive-structured-v2"


class RecursiveSplitter(BaseSplitter):
    """Structure-aware splitter preserving headings, paragraphs, sentences, and page spans."""

    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, document: Document) -> list[Chunk]:
        text = document.text
        if not text:
            return []

        chunks: list[Chunk] = []
        start = 0
        text_len = len(text)
        page_markers = _page_markers(text)

        while start < text_len:
            end, is_page_boundary = _choose_split_end(
                text,
                start=start,
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
            )
            chunk_text = text[start:end]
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
                    chunker_version=CHUNKER_VERSION,
                )
            )
            if end >= text_len:
                break
            start = _choose_next_start(
                text,
                start=start,
                end=end,
                chunk_overlap=self.chunk_overlap,
                is_page_boundary=is_page_boundary,
            )

        return chunks


def _choose_split_end(
    text: str,
    *,
    start: int,
    chunk_size: int,
    chunk_overlap: int,
) -> tuple[int, bool]:
    """Select the cleanest structural boundary within [min_end, max_end]."""
    text_len = len(text)
    max_end = min(start + chunk_size, text_len)
    if max_end >= text_len:
        return text_len, False

    min_end = max(start + chunk_overlap + 1, start + int(chunk_size * 0.45))
    if min_end >= max_end:
        return max_end, False

    window = text[min_end:max_end]

    # 1. 优先在物理页码标记前切分，避免单块跨越多个物理页导致跳页与页码命中偏差
    page_matches = list(_PAGE_MARKER_PATTERN.finditer(window))
    for match in reversed(page_matches):
        cut = min_end + match.start()
        if cut >= min_end and cut > start + chunk_overlap:
            return cut, True

    # 2. 其次在 Markdown 标题前切分，让每个章节标题自然留在新块开头
    heading_matches = list(_HEADING_BOUNDARY_PATTERN.finditer(window))
    if heading_matches:
        cut = min_end + heading_matches[-1].end()
        if cut > start + chunk_overlap:
            return cut, False

    # 3. 再次在空行段落边界后切分
    para_matches = list(_PARAGRAPH_BREAK_PATTERN.finditer(window))
    if para_matches:
        cut = min_end + para_matches[-1].end()
        if cut > start + chunk_overlap:
            return cut, False

    # 4. 在换行处切分，保护表格行、列表项和代码行不被拦腰斩断
    newline_pos = window.rfind("\n")
    if newline_pos != -1:
        cut = min_end + newline_pos + 1
        if cut > start + chunk_overlap:
            return cut, False

    # 5. 在中英文句末标点后切分，保持句子完整
    sentence_matches = list(_SENTENCE_END_PATTERN.finditer(window))
    if sentence_matches:
        cut = min_end + sentence_matches[-1].end()
        if cut > start + chunk_overlap:
            return cut, False

    # 6. 在逗号或空白处切分，避免英文单词被截断
    clause_matches = list(_CLAUSE_BREAK_PATTERN.finditer(window))
    if clause_matches:
        cut = min_end + clause_matches[-1].end()
        if cut > start + chunk_overlap:
            return cut, False

    return max_end, False


def _choose_next_start(
    text: str,
    *,
    start: int,
    end: int,
    chunk_overlap: int,
    is_page_boundary: bool,
) -> int:
    """Compute the next chunk start with clean overlap snapping and no cross-page bleed."""
    if chunk_overlap <= 0 or is_page_boundary:
        return end

    raw_next = max(start + 1, end - chunk_overlap)
    # 防止重叠回溯跨过物理页码标记，导致下一页块被误标为上一页
    page_inside = list(_PAGE_MARKER_PATTERN.finditer(text, raw_next, end))
    if page_inside:
        return max(start + 1, page_inside[-1].start())

    snap_limit = min(end - 1, raw_next + chunk_overlap // 2)
    if snap_limit > raw_next:
        snap_match = _OVERLAP_SNAP_PATTERN.search(text, raw_next, snap_limit)
        if snap_match is not None and snap_match.end() < end:
            return max(start + 1, snap_match.end())

    return raw_next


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
