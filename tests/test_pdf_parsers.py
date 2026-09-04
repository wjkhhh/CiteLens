# 功能：验证 PDF parser adapter、依赖错误映射和文本质量基准。
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from agent_mini.ingestion.loaders.pdf_parsers import (
    CallablePdfParser,
    HybridPdfParser,
    MarkItDownPdfParser,
    PdfParserConversionError,
    PdfParserDependencyError,
    PdfParserOutput,
    PdfTextQualityPolicy,
    PyMuPdfParser,
)


class StubParser:
    def __init__(self, name: str, *, text: str = "", error: Exception | None = None):
        self.name = name
        self.text = text
        self.error = error

    def parse(self, _path):
        if self.error is not None:
            raise self.error
        return self.text


@pytest.mark.parametrize(
    ("text", "acceptable", "reason"),
    [
        ("A", True, None),
        ("中文", True, None),
        ("", False, "empty_text"),
        ("  \n\t", False, "empty_text"),
        ("--- !!!", False, "no_alphanumeric_text"),
        ("alpha" + "\x00" * 2, False, "too_many_control_characters"),
    ],
)
def test_pdf_text_quality_policy(text, acceptable, reason):
    report = PdfTextQualityPolicy().evaluate(text)

    assert report.acceptable is acceptable
    assert report.reason == reason
    assert report.to_dict()["control_char_ratio"] == report.control_char_ratio


def test_layout_control_characters_are_allowed():
    report = PdfTextQualityPolicy().evaluate("alpha\n\rbeta\tgama\fdelta")

    assert report.acceptable is True
    assert report.control_char_ratio == 0.0


def test_callable_parser_preserves_injected_converter(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    parser = CallablePdfParser(lambda path: f"parsed:{path.name}")

    assert parser.name == "injected-converter"
    assert parser.parse(pdf_path) == "parsed:guide.pdf"


def test_markitdown_parser_maps_missing_dependency(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "markitdown", None)

    with pytest.raises(PdfParserDependencyError, match="MarkItDown"):
        MarkItDownPdfParser().parse(tmp_path / "guide.pdf")


def test_markitdown_parser_returns_text_content(monkeypatch, tmp_path):
    converted_paths: list[str] = []

    class FakeMarkItDown:
        def convert(self, path: str) -> SimpleNamespace:
            converted_paths.append(path)
            return SimpleNamespace(text_content="converted guide")

    monkeypatch.setitem(sys.modules, "markitdown", SimpleNamespace(MarkItDown=FakeMarkItDown))
    pdf_path = tmp_path / "guide.pdf"

    assert MarkItDownPdfParser().parse(pdf_path) == "converted guide"
    assert converted_paths == [str(pdf_path)]


def test_markitdown_parser_maps_conversion_failure(monkeypatch, tmp_path):
    class FakeMarkItDown:
        def convert(self, path: str) -> SimpleNamespace:
            del path
            raise ValueError("broken pdf")

    monkeypatch.setitem(sys.modules, "markitdown", SimpleNamespace(MarkItDown=FakeMarkItDown))

    with pytest.raises(PdfParserConversionError, match="MarkItDown"):
        MarkItDownPdfParser().parse(tmp_path / "guide.pdf")


def test_markitdown_parser_rejects_non_string_text_content(monkeypatch, tmp_path):
    class FakeMarkItDown:
        def convert(self, path: str) -> SimpleNamespace:
            del path
            return SimpleNamespace(text_content=b"not text")

    monkeypatch.setitem(sys.modules, "markitdown", SimpleNamespace(MarkItDown=FakeMarkItDown))

    with pytest.raises(PdfParserConversionError, match="non-text"):
        MarkItDownPdfParser().parse(tmp_path / "guide.pdf")


def test_pymupdf_parser_preserves_page_boundaries(monkeypatch, tmp_path):
    class FakeDocument:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def __iter__(self):
            return iter(
                [
                    SimpleNamespace(get_text=lambda *args, **kwargs: "page one"),
                    SimpleNamespace(get_text=lambda *args, **kwargs: "page two"),
                ]
            )

    monkeypatch.setitem(
        sys.modules,
        "pymupdf",
        SimpleNamespace(open=lambda _: FakeDocument()),
    )

    assert PyMuPdfParser().parse(tmp_path / "guide.pdf") == "page one\fpage two"


def test_pymupdf_parser_maps_conversion_failure(monkeypatch, tmp_path):
    def fail(_):
        raise ValueError("broken pdf")

    monkeypatch.setitem(sys.modules, "pymupdf", SimpleNamespace(open=fail))

    with pytest.raises(PdfParserConversionError, match="PyMuPDF"):
        PyMuPdfParser().parse(tmp_path / "guide.pdf")


def test_hybrid_parser_preserves_markdown_while_mapping_physical_pages(tmp_path):
    markdown = (
        "# Revenue\n\n"
        "| Year | Value |\n"
        "| --- | --- |\n"
        "| 2024 | 42 |\n\n"
        "# Risks\n\n"
        "Supply chain pressure remains elevated."
    )
    page_text = "Revenue Year Value 2024 42\fRisks Supply chain pressure remains elevated."
    parser = HybridPdfParser(
        markdown_parser=StubParser("markitdown", text=markdown),
        page_parser=StubParser("pymupdf", text=page_text),
    )

    result = parser.parse(tmp_path / "report.pdf")

    assert isinstance(result, PdfParserOutput)
    pages = result.text.split("\f")
    assert len(pages) == 2
    assert "| Year | Value |" in pages[0]
    assert "Supply chain pressure" in pages[1]
    assert result.metadata["hybrid_mode"] == "mapped"
    assert result.metadata["physical_page_count"] == 2
    assert result.metadata["low_confidence_blocks"] >= 0


def test_hybrid_parser_falls_back_to_markdown_when_page_parser_fails(tmp_path):
    parser = HybridPdfParser(
        markdown_parser=StubParser("markitdown", text="# Table\n\n| A | B |"),
        page_parser=StubParser(
            "pymupdf",
            error=PdfParserConversionError("page extraction failed"),
        ),
    )

    result = parser.parse(tmp_path / "report.pdf")

    assert result.text == "# Table\n\n| A | B |"
    assert result.metadata["hybrid_mode"] == "markitdown_fallback"
    assert result.metadata["physical_page_count"] is None


def test_hybrid_parser_falls_back_to_page_text_when_markdown_parser_fails(tmp_path):
    parser = HybridPdfParser(
        markdown_parser=StubParser(
            "markitdown",
            error=PdfParserConversionError("markdown failed"),
        ),
        page_parser=StubParser("pymupdf", text="page one\fpage two"),
    )

    result = parser.parse(tmp_path / "report.pdf")

    assert result.text == "page one\fpage two"
    assert result.metadata["hybrid_mode"] == "pymupdf_fallback"
    assert result.metadata["physical_page_count"] == 2


def test_hybrid_parser_falls_back_to_page_text_when_markdown_text_is_unusable(tmp_path):
    parser = HybridPdfParser(
        markdown_parser=StubParser("markitdown", text=" \n\t"),
        page_parser=StubParser("pymupdf", text="page one\fpage two"),
    )

    result = parser.parse(tmp_path / "report.pdf")

    assert result.text == "page one\fpage two"
    assert result.metadata["hybrid_mode"] == "pymupdf_fallback"
    assert result.metadata["physical_page_count"] == 2


def test_hybrid_parser_falls_back_to_markdown_when_page_text_is_unusable(tmp_path):
    parser = HybridPdfParser(
        markdown_parser=StubParser("markitdown", text="# Table\n\n| A | B |"),
        page_parser=StubParser("pymupdf", text="\f \n"),
    )

    result = parser.parse(tmp_path / "report.pdf")

    assert result.text == "# Table\n\n| A | B |"
    assert result.metadata["hybrid_mode"] == "markitdown_fallback"
    assert result.metadata["physical_page_count"] is None


def test_hybrid_parser_raises_normalized_error_when_both_parsers_fail(tmp_path):
    parser = HybridPdfParser(
        markdown_parser=StubParser(
            "markitdown",
            error=PdfParserConversionError("markdown secret"),
        ),
        page_parser=StubParser(
            "pymupdf",
            error=PdfParserConversionError("page secret"),
        ),
    )

    with pytest.raises(PdfParserConversionError, match="Hybrid PDF parsing failed") as exc_info:
        parser.parse(tmp_path / "report.pdf")

    assert "secret" not in str(exc_info.value)
