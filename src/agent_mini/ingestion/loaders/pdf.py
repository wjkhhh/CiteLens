# 功能：编排 PDF parser fallback，评估文本质量并生成 canonical Markdown Document。
"""PDF loader with parser fallback and quality-aware conversion."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal, TypedDict

from agent_mini.core.types import Document, ImageCaption
from agent_mini.ingestion.cleaning import clean_pdf_pages
from agent_mini.ingestion.file_integrity import compute_file_sha256
from agent_mini.ingestion.image_caption_service import (
    ImageCaptionExtractionReport,
    ImageCaptionExtractionResult,
    PdfImageCaptionService,
)
from agent_mini.ingestion.image_captions import normalize_image_captions
from agent_mini.ingestion.loaders.base import BaseLoader
from agent_mini.ingestion.loaders.pdf_parsers import (
    CallablePdfParser,
    MarkItDownPdfParser,
    PdfParser,
    PdfParserConversionError,
    PdfParserDependencyError,
    PdfParserOutput,
    PdfTextQualityPolicy,
    PdfTextQualityReport,
    PyMuPdfParser,
)

PdfConverter = Callable[[Path], str]
ImageCaptionExtractor = (
    Callable[
        [Path],
        ImageCaptionExtractionResult | Sequence[ImageCaption | Mapping[str, object]],
    ]
    | PdfImageCaptionService
)
AttemptStatus = Literal["accepted", "dependency_missing", "parser_error", "quality_rejected"]


class ParserAttempt(TypedDict):
    parser: str
    status: AttemptStatus
    reason: str | None


class PdfLoaderError(RuntimeError):
    """Raised when no PDF parser can produce acceptable text."""


class PdfLoader(BaseLoader):
    """Loads PDF files into canonical Markdown using an ordered parser chain."""

    parser_version = "pdf-loader-v2"

    def __init__(
        self,
        converter: PdfConverter | None = None,
        *,
        parsers: Sequence[PdfParser] | None = None,
        quality_policy: PdfTextQualityPolicy | None = None,
        image_caption_extractor: ImageCaptionExtractor | None = None,
        parser_version: str | None = None,
    ) -> None:
        if converter is not None and parsers is not None:
            raise ValueError("converter and parsers cannot be provided together.")
        if converter is not None:
            resolved_parsers: Sequence[PdfParser] = [CallablePdfParser(converter)]
        elif parsers is not None:
            resolved_parsers = parsers
        else:
            resolved_parsers = [MarkItDownPdfParser(), PyMuPdfParser()]
        if not resolved_parsers:
            raise ValueError("At least one PDF parser is required.")
        self._parsers = tuple(resolved_parsers)
        self._quality_policy = quality_policy or PdfTextQualityPolicy()
        self._image_caption_extractor = image_caption_extractor
        self.parser_version = parser_version or type(self).parser_version

    @property
    def image_caption_extractor(self) -> ImageCaptionExtractor | None:
        return self._image_caption_extractor

    def load(self, path: str | Path, *, collection: str = "default") -> Document:
        pdf_path = Path(path)
        if pdf_path.suffix.lower() != ".pdf":
            raise ValueError(f"PDF loader only supports .pdf files: {pdf_path}")
        if not pdf_path.exists():
            raise FileNotFoundError(pdf_path)

        (
            raw_text,
            parser_name,
            fallback_used,
            attempts,
            quality_report,
            parser_details,
        ) = self._convert(pdf_path)
        pages = clean_pdf_pages(_split_pages(raw_text))
        markdown = _to_canonical_markdown(title=pdf_path.stem, pages=pages)
        file_hash = compute_file_sha256(pdf_path)
        image_captions, image_caption_report = self._extract_image_captions(pdf_path)
        metadata = {
            "source_path": str(pdf_path),
            "doc_type": "pdf",
            "title": pdf_path.stem,
            "page_count": len(pages),
            "images": [],
            "image_captions": [caption.to_dict() for caption in image_captions],
            "parser": parser_name,
            "fallback_used": fallback_used,
            "parser_attempts": attempts,
            "pdf_quality": quality_report.to_dict(),
        }
        if image_caption_report is not None:
            metadata["image_caption_report"] = image_caption_report.to_dict()
        if parser_details:
            metadata["parser_details"] = parser_details

        return Document(
            id=file_hash,
            source=str(pdf_path),
            text=markdown,
            metadata=metadata,
            collection=collection,
            content_hash=file_hash,
            parser_version=self.parser_version,
        )

    def _extract_image_captions(
        self, path: Path
    ) -> tuple[tuple[ImageCaption, ...], ImageCaptionExtractionReport | None]:
        if self._image_caption_extractor is None:
            return (), None
        try:
            if isinstance(self._image_caption_extractor, PdfImageCaptionService):
                extracted = self._image_caption_extractor.extract(path)
            else:
                extracted = self._image_caption_extractor(path)
            if isinstance(extracted, ImageCaptionExtractionResult):
                return normalize_image_captions(extracted.captions), extracted.report
            return normalize_image_captions(extracted), None
        except Exception:
            return (
                (),
                ImageCaptionExtractionReport(
                    enabled=True,
                    discovered=0,
                    eligible=0,
                    unique_requests=0,
                    succeeded=0,
                    failed=0,
                    skipped=0,
                    reasons={"extractor_error": 1},
                ),
            )

    def _convert(
        self, path: Path
    ) -> tuple[
        str,
        str,
        bool,
        list[ParserAttempt],
        PdfTextQualityReport,
        dict[str, object],
    ]:
        attempts: list[ParserAttempt] = []
        for index, parser in enumerate(self._parsers):
            try:
                output = parser.parse(path)
            except PdfParserDependencyError:
                attempts.append(
                    {"parser": parser.name, "status": "dependency_missing", "reason": None}
                )
                continue
            except PdfParserConversionError:
                attempts.append({"parser": parser.name, "status": "parser_error", "reason": None})
                continue
            except Exception:
                attempts.append({"parser": parser.name, "status": "parser_error", "reason": None})
                continue

            if isinstance(output, PdfParserOutput):
                text = output.text
                parser_details = output.metadata
            else:
                text = output
                parser_details = {}
            quality = self._quality_policy.evaluate(text)
            if not quality.acceptable:
                attempts.append(
                    {
                        "parser": parser.name,
                        "status": "quality_rejected",
                        "reason": quality.reason,
                    }
                )
                continue

            attempts.append({"parser": parser.name, "status": "accepted", "reason": None})
            return text, parser.name, index > 0, attempts, quality, parser_details

        attempts_text = _format_attempts(attempts)
        if all(attempt["status"] == "dependency_missing" for attempt in attempts):
            raise PdfLoaderError(
                "No PDF parser dependency is installed. Install agent-mini[pdf]. "
                f"Attempts: {attempts_text}"
            )
        if any(attempt["status"] == "quality_rejected" for attempt in attempts):
            raise PdfLoaderError(
                "No usable text was extracted from the PDF; OCR may be required. "
                f"Attempts: {attempts_text}"
            )
        raise PdfLoaderError(f"All PDF parsers failed. Attempts: {attempts_text}")


def _format_attempts(attempts: Sequence[ParserAttempt]) -> str:
    return ", ".join(
        f"{attempt['parser']}={attempt['status']}"
        + (f"({attempt['reason']})" if attempt["reason"] else "")
        for attempt in attempts
    )


def _split_pages(text: str) -> list[str]:
    pages = [page.strip() for page in text.split("\f")]
    return pages or [""]


def _to_canonical_markdown(*, title: str, pages: list[str]) -> str:
    lines = [f"# {title}", ""]
    for index, page_text in enumerate(pages, start=1):
        lines.append(f"<!-- page: {index} -->")
        if page_text:
            lines.append(page_text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"
