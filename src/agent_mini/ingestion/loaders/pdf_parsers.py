# 功能：定义 PDF parser adapter、可选依赖边界和文本质量评估。
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class PdfParserOutput:
    text: str
    metadata: dict[str, object]


class PdfParser(Protocol):
    name: str

    def parse(self, path: Path) -> str | PdfParserOutput: ...


class PdfParserError(RuntimeError):
    """Base error raised by one PDF parser adapter."""


class PdfParserDependencyError(PdfParserError):
    """Raised when one optional parser dependency is unavailable."""


class PdfParserConversionError(PdfParserError):
    """Raised when one parser cannot convert a PDF."""


@dataclass(frozen=True)
class PdfTextQualityReport:
    non_whitespace_chars: int
    alphanumeric_chars: int
    control_char_ratio: float
    acceptable: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class PdfTextQualityPolicy:
    def __init__(self, *, max_control_char_ratio: float = 0.05) -> None:
        if not 0.0 <= max_control_char_ratio <= 1.0:
            raise ValueError("max_control_char_ratio must be between 0 and 1.")
        self.max_control_char_ratio = max_control_char_ratio

    def evaluate(self, text: str) -> PdfTextQualityReport:
        non_whitespace_chars = sum(not char.isspace() for char in text)
        alphanumeric_chars = sum(char.isalnum() for char in text)
        allowed_controls = {"\n", "\r", "\t", "\f"}
        control_chars = sum(
            unicodedata.category(char) == "Cc" and char not in allowed_controls for char in text
        )
        control_char_ratio = control_chars / max(len(text), 1)
        reason = None
        if non_whitespace_chars == 0:
            reason = "empty_text"
        elif alphanumeric_chars == 0:
            reason = "no_alphanumeric_text"
        elif control_char_ratio > self.max_control_char_ratio:
            reason = "too_many_control_characters"
        return PdfTextQualityReport(
            non_whitespace_chars=non_whitespace_chars,
            alphanumeric_chars=alphanumeric_chars,
            control_char_ratio=control_char_ratio,
            acceptable=reason is None,
            reason=reason,
        )


class CallablePdfParser:
    name = "injected-converter"

    def __init__(self, converter: Callable[[Path], str]) -> None:
        self.converter = converter

    def parse(self, path: Path) -> str:
        try:
            return self.converter(path)
        except Exception as exc:
            raise PdfParserConversionError("Injected PDF converter failed.") from exc


class MarkItDownPdfParser:
    name = "markitdown"

    def parse(self, path: Path) -> str:
        try:
            from markitdown import MarkItDown  # type: ignore[import-not-found]
        except (ImportError, ModuleNotFoundError) as exc:
            raise PdfParserDependencyError("MarkItDown PDF dependency is unavailable.") from exc
        try:
            result = MarkItDown().convert(str(path))
        except Exception as exc:
            raise PdfParserConversionError("MarkItDown failed to convert the PDF.") from exc
        text = getattr(result, "text_content", None)
        if not isinstance(text, str):
            raise PdfParserConversionError("MarkItDown returned non-text content.")
        return text


class PyMuPdfParser:
    name = "pymupdf"

    def parse(self, path: Path) -> str:
        try:
            import pymupdf  # type: ignore[import-not-found]
        except (ImportError, ModuleNotFoundError) as exc:
            raise PdfParserDependencyError("PyMuPDF dependency is unavailable.") from exc
        try:
            with pymupdf.open(str(path)) as document:
                return "\f".join(page.get_text("text", sort=True) for page in document)
        except Exception as exc:
            raise PdfParserConversionError("PyMuPDF failed to convert the PDF.") from exc


class HybridPdfParser:
    name = "hybrid"

    def __init__(
        self,
        *,
        markdown_parser: PdfParser | None = None,
        page_parser: PdfParser | None = None,
    ) -> None:
        self._markdown_parser = markdown_parser or MarkItDownPdfParser()
        self._page_parser = page_parser or PyMuPdfParser()

    def parse(self, path: Path) -> PdfParserOutput:
        markdown_text, markdown_error = _try_parse_text(self._markdown_parser, path)
        page_text, page_error = _try_parse_text(self._page_parser, path)
        quality_policy = PdfTextQualityPolicy()
        if markdown_text is not None and not quality_policy.evaluate(markdown_text).acceptable:
            markdown_text = None
            markdown_error = PdfParserConversionError(
                "Hybrid Markdown parser returned unusable text."
            )
        if page_text is not None and not quality_policy.evaluate(page_text).acceptable:
            page_text = None
            page_error = PdfParserConversionError("Hybrid page parser returned unusable text.")

        if markdown_text is None and page_text is None:
            if isinstance(markdown_error, PdfParserDependencyError) and isinstance(
                page_error, PdfParserDependencyError
            ):
                raise PdfParserDependencyError(
                    "Hybrid PDF parser dependencies are unavailable."
                ) from markdown_error
            raise PdfParserConversionError("Hybrid PDF parsing failed.") from (
                markdown_error or page_error
            )

        if markdown_text is None:
            assert page_text is not None
            return PdfParserOutput(
                text=page_text,
                metadata={
                    "hybrid_mode": "pymupdf_fallback",
                    "physical_page_count": len(page_text.split("\f")),
                    "mapped_blocks": 0,
                    "low_confidence_blocks": 0,
                },
            )

        if page_text is None:
            return PdfParserOutput(
                text=markdown_text,
                metadata={
                    "hybrid_mode": "markitdown_fallback",
                    "physical_page_count": None,
                    "mapped_blocks": 0,
                    "low_confidence_blocks": 0,
                },
            )

        merged_text, mapped_blocks, low_confidence_blocks = _map_markdown_to_pages(
            markdown_text,
            page_text.split("\f"),
        )
        return PdfParserOutput(
            text=merged_text,
            metadata={
                "hybrid_mode": "mapped",
                "physical_page_count": len(page_text.split("\f")),
                "mapped_blocks": mapped_blocks,
                "low_confidence_blocks": low_confidence_blocks,
            },
        )


def _try_parse_text(parser: PdfParser, path: Path) -> tuple[str | None, PdfParserError | None]:
    try:
        result = parser.parse(path)
    except PdfParserError as exc:
        return None, exc
    except Exception as exc:
        error = PdfParserConversionError("PDF parser failed.")
        error.__cause__ = exc
        return None, error
    if isinstance(result, PdfParserOutput):
        return result.text, None
    if not isinstance(result, str):
        return None, PdfParserConversionError("PDF parser returned non-text content.")
    return result, None


def _map_markdown_to_pages(markdown_text: str, physical_pages: list[str]) -> tuple[str, int, int]:
    if not physical_pages:
        physical_pages = [""]
    blocks = [
        block.strip() for block in re.split(r"\n[ \t]*\n+", markdown_text.strip()) if block.strip()
    ]
    if not blocks:
        return "\f".join("" for _ in physical_pages), 0, 0

    page_tokens = [_token_counts(page) for page in physical_pages]
    scores = [
        [_token_recall(_token_counts(block), tokens) for tokens in page_tokens] for block in blocks
    ]
    best_pages = [max(range(len(physical_pages)), key=lambda page: row[page]) for row in scores]
    confident = [row[page] >= 0.2 for row, page in zip(scores, best_pages, strict=True)]

    last_page = 0
    for index, is_confident in enumerate(confident):
        if is_confident:
            best_pages[index] = max(last_page, best_pages[index])
            last_page = best_pages[index]

    for index, is_confident in enumerate(confident):
        if is_confident:
            continue
        previous = next(
            (best_pages[pos] for pos in range(index - 1, -1, -1) if confident[pos]),
            None,
        )
        following = next(
            (best_pages[pos] for pos in range(index + 1, len(blocks)) if confident[pos]),
            None,
        )
        best_pages[index] = previous if previous is not None else following or 0

    for index in range(1, len(best_pages)):
        best_pages[index] = max(best_pages[index - 1], best_pages[index])

    mapped_pages: list[list[str]] = [[] for _ in physical_pages]
    for block, page in zip(blocks, best_pages, strict=True):
        mapped_pages[min(page, len(mapped_pages) - 1)].append(block)
    return (
        "\f".join("\n\n".join(page_blocks) for page_blocks in mapped_pages),
        sum(confident),
        len(blocks) - sum(confident),
    )


def _token_counts(text: str) -> Counter[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return Counter(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", normalized))


def _token_recall(source: Counter[str], target: Counter[str]) -> float:
    total = sum(source.values())
    if total == 0:
        return 0.0
    overlap = sum((source & target).values())
    return overlap / total
