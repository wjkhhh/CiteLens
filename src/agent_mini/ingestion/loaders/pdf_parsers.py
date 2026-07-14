# 功能：定义 PDF parser adapter、可选依赖边界和文本质量评估。
from __future__ import annotations

import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol


class PdfParser(Protocol):
    name: str

    def parse(self, path: Path) -> str: ...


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
