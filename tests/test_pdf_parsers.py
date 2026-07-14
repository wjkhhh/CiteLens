# 功能：验证 PDF parser adapter、依赖错误映射和文本质量基准。
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from agent_mini.ingestion.loaders.pdf_parsers import (
    CallablePdfParser,
    MarkItDownPdfParser,
    PdfParserConversionError,
    PdfParserDependencyError,
    PdfTextQualityPolicy,
    PyMuPdfParser,
)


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
