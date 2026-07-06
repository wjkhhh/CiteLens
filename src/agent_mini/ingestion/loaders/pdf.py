# 功能：将 PDF 文件解析为 canonical Markdown Document，并保留基础 metadata。
"""PDF loader with a MarkItDown-first conversion strategy."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from agent_mini.core.types import Document
from agent_mini.ingestion.file_integrity import compute_file_sha256
from agent_mini.ingestion.loaders.base import BaseLoader

PdfConverter = Callable[[Path], str]


class PdfLoaderError(RuntimeError):
    """Raised when a PDF cannot be converted into text."""


class PdfLoader(BaseLoader):
    """Loads PDF files into canonical Markdown."""

    parser_version = "pdf-loader-v1"

    def __init__(self, converter: PdfConverter | None = None) -> None:
        self._converter = converter

    def load(self, path: str | Path, *, collection: str = "default") -> Document:
        pdf_path = Path(path)
        if pdf_path.suffix.lower() != ".pdf":
            raise ValueError(f"PDF loader only supports .pdf files: {pdf_path}")
        if not pdf_path.exists():
            raise FileNotFoundError(pdf_path)

        raw_text = self._convert(pdf_path)
        pages = _split_pages(raw_text)
        markdown = _to_canonical_markdown(title=pdf_path.stem, pages=pages)
        file_hash = compute_file_sha256(pdf_path)

        return Document(
            id=file_hash,
            source=str(pdf_path),
            text=markdown,
            metadata={
                "source_path": str(pdf_path),
                "doc_type": "pdf",
                "title": pdf_path.stem,
                "page_count": len(pages),
                "images": [],
                "parser": "injected-converter" if self._converter else "markitdown",
            },
            collection=collection,
            content_hash=file_hash,
            parser_version=self.parser_version,
        )

    def _convert(self, path: Path) -> str:
        if self._converter is not None:
            return self._converter(path)

        try:
            from markitdown import MarkItDown  # type: ignore[import-not-found]
        except ImportError as exc:
            raise PdfLoaderError(
                "MarkItDown is required for default PDF conversion. "
                "Install it or inject a converter into PdfLoader."
            ) from exc

        try:
            result = MarkItDown().convert(str(path))
        except Exception as exc:  # pragma: no cover - external dependency boundary
            raise PdfLoaderError(f"Failed to convert PDF with MarkItDown: {path}") from exc

        text_content = getattr(result, "text_content", None)
        if not isinstance(text_content, str) or not text_content.strip():
            raise PdfLoaderError(f"MarkItDown returned empty content for PDF: {path}")
        return text_content


def _split_pages(text: str) -> list[str]:
    pages = [page.strip() for page in text.split("\f")]
    pages = [page for page in pages if page]
    return pages or [""]


def _to_canonical_markdown(*, title: str, pages: list[str]) -> str:
    lines = [f"# {title}", ""]
    for index, page_text in enumerate(pages, start=1):
        lines.append(f"<!-- page: {index} -->")
        if page_text:
            lines.append(page_text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"
