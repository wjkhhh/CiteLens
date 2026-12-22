# 功能：提供零外部依赖的 PDF 页级文本规则清洗，去除重复页眉页脚、孤立页码行与不可见控制字符。
"""Rule-based PDF page cleaner for removing running headers, footers, and noise."""

from __future__ import annotations

import re
from collections import Counter

_INVISIBLE_CHARS_PATTERN = re.compile(r"[\u200b-\u200d\ufeff\uffff]")
_MULTI_BLANK_LINES_PATTERN = re.compile(r"\n{3,}")
_WHITESPACE_RUN_PATTERN = re.compile(r"\s+")
_DIGITS_PATTERN = re.compile(r"\d+")
_STANDALONE_PAGE_NUM_PATTERN = re.compile(
    r"^\s*[-—–·•|]*\s*(?:(?:page|p\.)\s*)?\d+(?:\s*(?:/|of)\s*\d+)?\s*[-—–·•|]*\s*$"
    r"|^\s*第\s*\d+\s*页(?:\s*/\s*共\s*\d+\s*页)?\s*$",
    re.IGNORECASE,
)

_MIN_PAGES_FOR_REPEATING_DETECTION = 3
_MIN_REPEAT_COUNT = 3
_MAX_HEADER_FOOTER_CHARS = 90


def clean_pdf_pages(pages: list[str]) -> list[str]:
    """Clean control noise and strip repeating running headers/footers on multi-page PDFs."""
    normalized_pages = [_normalize_page_text(page) for page in pages]
    if len(normalized_pages) < _MIN_PAGES_FOR_REPEATING_DETECTION:
        return normalized_pages

    top_counts: Counter[str] = Counter()
    bottom_counts: Counter[str] = Counter()
    page_lines_list: list[list[str]] = []

    for page in normalized_pages:
        lines = page.splitlines()
        page_lines_list.append(lines)
        first_idx = _first_non_empty_index(lines)
        last_idx = _last_non_empty_index(lines)
        if first_idx is not None:
            sig = _header_footer_signature(lines[first_idx])
            if sig and len(sig) <= _MAX_HEADER_FOOTER_CHARS:
                top_counts[sig] += 1
        if last_idx is not None and last_idx != first_idx:
            sig = _header_footer_signature(lines[last_idx])
            if sig and len(sig) <= _MAX_HEADER_FOOTER_CHARS:
                bottom_counts[sig] += 1

    repeating_headers = {sig for sig, count in top_counts.items() if count >= _MIN_REPEAT_COUNT}
    repeating_footers = {sig for sig, count in bottom_counts.items() if count >= _MIN_REPEAT_COUNT}

    cleaned_pages: list[str] = []
    for original_page, lines in zip(normalized_pages, page_lines_list, strict=True):
        mutable = list(lines)
        first_idx = _first_non_empty_index(mutable)
        if first_idx is not None:
            first_line = mutable[first_idx]
            if _header_footer_signature(
                first_line
            ) in repeating_headers or _is_standalone_page_number(first_line):
                mutable[first_idx] = ""

        last_idx = _last_non_empty_index(mutable)
        if last_idx is not None:
            last_line = mutable[last_idx]
            if _header_footer_signature(
                last_line
            ) in repeating_footers or _is_standalone_page_number(last_line):
                mutable[last_idx] = ""

        candidate = _collapse_blank_lines("\n".join(mutable).strip())
        cleaned_pages.append(candidate if candidate else original_page)

    return cleaned_pages


def _normalize_page_text(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _INVISIBLE_CHARS_PATTERN.sub("", cleaned)
    return _collapse_blank_lines(cleaned.strip())


def _collapse_blank_lines(text: str) -> str:
    return _MULTI_BLANK_LINES_PATTERN.sub("\n\n", text)


def _first_non_empty_index(lines: list[str]) -> int | None:
    for idx, line in enumerate(lines):
        if line.strip():
            return idx
    return None


def _last_non_empty_index(lines: list[str]) -> int | None:
    for idx in range(len(lines) - 1, -1, -1):
        if lines[idx].strip():
            return idx
    return None


def _header_footer_signature(line: str) -> str:
    compact = _WHITESPACE_RUN_PATTERN.sub(" ", line.strip()).lower()
    if not compact:
        return ""
    return _DIGITS_PATTERN.sub("#", compact)


def _is_standalone_page_number(line: str) -> bool:
    return bool(_STANDALONE_PAGE_NUM_PATTERN.match(line))
