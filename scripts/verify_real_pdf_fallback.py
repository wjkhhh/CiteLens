# 功能：生成真实 PDF 并验证主 parser 失败后由 PyMuPDF 完成 fallback。
from __future__ import annotations

import importlib.util
import tempfile
from dataclasses import dataclass
from pathlib import Path

from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.loaders.pdf_parsers import (
    MarkItDownPdfParser,
    PdfParserConversionError,
    PdfTextQualityPolicy,
    PyMuPdfParser,
)


@dataclass(frozen=True)
class RealPdfFallbackResult:
    page_count: int
    parser: str
    fallback_used: bool
    quality_acceptable: bool


class ForcedFailureParser:
    name = "forced-primary"

    def parse(self, path: Path) -> str:
        del path
        raise PdfParserConversionError("Forced primary parser failure.")


def verify_real_pdf_fallback() -> RealPdfFallbackResult:
    import pymupdf

    with tempfile.TemporaryDirectory(prefix="agent-mini-pdf-fallback-") as temp_root:
        pdf_path = Path(temp_root) / "fallback.pdf"
        with pymupdf.open() as document:
            for text in ("Alpha fallback page", "Beta fallback page"):
                page = document.new_page()
                page.insert_text((72, 72), text)
            document.save(str(pdf_path))

        primary_text = MarkItDownPdfParser().parse(pdf_path)
        primary_quality = PdfTextQualityPolicy().evaluate(primary_text)
        if not primary_quality.acceptable:
            raise RuntimeError("MarkItDown text did not pass the quality policy.")
        if not all(text in primary_text for text in ("Alpha fallback page", "Beta fallback page")):
            raise RuntimeError("MarkItDown did not extract the generated PDF text.")

        loaded = PdfLoader(parsers=[ForcedFailureParser(), PyMuPdfParser()]).load(
            pdf_path, collection="pdf-smoke"
        )
        if loaded.metadata["parser"] != "pymupdf":
            raise RuntimeError("PyMuPDF was not selected as the fallback parser.")
        if loaded.metadata["page_count"] != 2:
            raise RuntimeError("The fallback PDF did not preserve two pages.")
        if loaded.metadata["fallback_used"] is not True:
            raise RuntimeError("The fallback flag was not recorded.")
        if loaded.metadata["pdf_quality"]["acceptable"] is not True:
            raise RuntimeError("The fallback text did not pass the quality policy.")
        if [attempt["status"] for attempt in loaded.metadata["parser_attempts"]] != [
            "parser_error",
            "accepted",
        ]:
            raise RuntimeError("Parser attempts did not record fallback execution.")
        return RealPdfFallbackResult(
            page_count=loaded.metadata["page_count"],
            parser=loaded.metadata["parser"],
            fallback_used=loaded.metadata["fallback_used"],
            quality_acceptable=loaded.metadata["pdf_quality"]["acceptable"],
        )


def main(argv: list[str] | None = None) -> int:
    del argv
    missing_dependencies = [
        dependency
        for dependency in ("markitdown", "pymupdf")
        if importlib.util.find_spec(dependency) is None
    ]
    if missing_dependencies:
        print(
            "SKIP: Real PDF fallback requires MarkItDown and PyMuPDF; install with "
            'pip install -e ".[pdf]" (agent-mini[pdf]).'
        )
        return 0

    try:
        result = verify_real_pdf_fallback()
    except Exception as exc:
        print(f"FAIL: Real PDF fallback - {type(exc).__name__}: {exc}")
        return 1

    print(
        "PASS: Real PDF fallback - "
        f"parser={result.parser!r} pages={result.page_count} "
        f"fallback={result.fallback_used} quality={result.quality_acceptable}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
