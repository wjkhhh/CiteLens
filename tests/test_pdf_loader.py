# 功能：验证 PDF Loader 的 canonical Markdown 输出契约和错误处理。
from pathlib import Path

import pytest

from agent_mini.ingestion.loaders import PdfLoader, PdfLoaderError


def test_pdf_loader_outputs_document_with_markdown_and_metadata(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    def fake_converter(path: Path) -> str:
        assert path == pdf_path
        return "First page text\n\n\f\nSecond page text"

    document = PdfLoader(converter=fake_converter).load(pdf_path, collection="docs")

    assert document.source == str(pdf_path)
    assert document.collection == "docs"
    assert document.metadata["doc_type"] == "pdf"
    assert document.metadata["source_path"] == str(pdf_path)
    assert document.metadata["page_count"] == 2
    assert document.metadata["parser"] == "injected-converter"
    assert document.parser_version == "pdf-loader-v1"
    assert document.content_hash is not None
    assert "# guide" in document.text
    assert "<!-- page: 1 -->" in document.text
    assert "<!-- page: 2 -->" in document.text
    assert "First page text" in document.text
    assert "Second page text" in document.text


def test_pdf_loader_rejects_non_pdf_path(tmp_path: Path) -> None:
    text_path = tmp_path / "guide.txt"
    text_path.write_text("not a pdf", encoding="utf-8")

    with pytest.raises(ValueError, match="PDF"):
        PdfLoader(converter=lambda path: "text").load(text_path)


def test_pdf_loader_reports_missing_converter_dependency(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    with pytest.raises(PdfLoaderError, match="MarkItDown"):
        PdfLoader().load(pdf_path)
