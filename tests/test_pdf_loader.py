# 功能：验证 PDF Loader 的 canonical Markdown 输出契约和错误处理。
from pathlib import Path

import pytest

from agent_mini.core.types import ImageCaption
from agent_mini.ingestion.image_caption_service import (
    ImageCaptionExtractionReport,
    ImageCaptionExtractionResult,
)
from agent_mini.ingestion.loaders import PdfLoader, PdfLoaderError
from agent_mini.ingestion.loaders.pdf_parsers import (
    PdfParserConversionError,
    PdfParserDependencyError,
    PdfParserOutput,
)
from agent_mini.libs.splitter.recursive import RecursiveSplitter


class StubParser:
    def __init__(self, name: str, *, text: str = "", error: Exception | None = None):
        self.name = name
        self.text = text
        self.error = error
        self.calls = 0

    def parse(self, path: Path) -> str:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.text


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
    assert document.parser_version == "pdf-loader-v2"
    assert document.content_hash is not None
    assert "# guide" in document.text
    assert "<!-- page: 1 -->" in document.text
    assert "<!-- page: 2 -->" in document.text
    assert "First page text" in document.text
    assert "Second page text" in document.text


def test_pdf_loader_uses_injected_parser_version(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    document = PdfLoader(
        converter=lambda _: "First page\fSecond page",
        parser_version="pdf-loader-v3:custom",
    ).load(pdf_path)

    assert document.parser_version == "pdf-loader-v3:custom"


def test_pdf_loader_preserves_empty_physical_pages(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    document = PdfLoader(converter=lambda _: "first\f\fthird").load(pdf_path)

    assert document.metadata["page_count"] == 3
    assert "<!-- page: 2 -->" in document.text
    assert "<!-- page: 3 -->" in document.text


def test_pdf_loader_exposes_parser_output_metadata(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    class OutputParser:
        name = "hybrid"

        def parse(self, _path: Path) -> PdfParserOutput:
            return PdfParserOutput(
                text="first\fsecond",
                metadata={
                    "hybrid_mode": "mapped",
                    "physical_page_count": 2,
                    "low_confidence_blocks": 1,
                },
            )

    document = PdfLoader(parsers=[OutputParser()]).load(pdf_path)

    assert document.metadata["parser"] == "hybrid"
    assert document.metadata["parser_details"] == {
        "hybrid_mode": "mapped",
        "physical_page_count": 2,
        "low_confidence_blocks": 1,
    }


def test_pdf_loader_rejects_non_pdf_path(tmp_path: Path) -> None:
    text_path = tmp_path / "guide.txt"
    text_path.write_text("not a pdf", encoding="utf-8")

    with pytest.raises(ValueError, match="PDF"):
        PdfLoader(converter=lambda path: "text").load(text_path)


def test_pdf_loader_uses_first_acceptable_parser(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    primary = StubParser("primary", text="alpha")
    fallback = StubParser("fallback", text="beta")

    document = PdfLoader(parsers=[primary, fallback]).load(pdf_path)

    assert document.metadata["parser"] == "primary"
    assert document.metadata["fallback_used"] is False
    assert document.metadata["parser_attempts"] == [
        {"parser": "primary", "status": "accepted", "reason": None}
    ]
    assert fallback.calls == 0


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (PdfParserDependencyError("missing"), "dependency_missing"),
        (PdfParserConversionError("broken"), "parser_error"),
    ],
)
def test_pdf_loader_falls_back_after_parser_error(
    tmp_path: Path, error: Exception, status: str
) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(
        parsers=[
            StubParser("primary", error=error),
            StubParser("fallback", text="page one\fpage two"),
        ]
    ).load(pdf_path)

    assert document.metadata["parser"] == "fallback"
    assert document.metadata["fallback_used"] is True
    assert document.metadata["parser_attempts"][0]["status"] == status
    assert document.metadata["parser_attempts"][1]["status"] == "accepted"
    assert document.metadata["pdf_quality"]["acceptable"] is True
    assert document.metadata["page_count"] == 2
    assert "<!-- page: 1 -->" in document.text
    assert "<!-- page: 2 -->" in document.text


def test_pdf_loader_normalizes_unexpected_parser_error_before_fallback(
    tmp_path: Path,
) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(
        parsers=[
            StubParser("primary", error=RuntimeError("secret")),
            StubParser("fallback", text="usable text"),
        ]
    ).load(pdf_path)

    assert document.metadata["parser"] == "fallback"
    assert document.metadata["fallback_used"] is True
    assert document.metadata["parser_attempts"] == [
        {"parser": "primary", "status": "parser_error", "reason": None},
        {"parser": "fallback", "status": "accepted", "reason": None},
    ]
    assert "secret" not in repr(document.metadata["parser_attempts"])


def test_pdf_loader_falls_back_after_quality_rejection(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(
        parsers=[
            StubParser("primary", text="---"),
            StubParser("fallback", text="usable text"),
        ]
    ).load(pdf_path)

    assert document.metadata["parser_attempts"][0] == {
        "parser": "primary",
        "status": "quality_rejected",
        "reason": "no_alphanumeric_text",
    }


def test_pdf_loader_keeps_converter_as_the_only_parser(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(converter=lambda _: "short").load(pdf_path)

    assert document.metadata["parser"] == "injected-converter"
    assert document.metadata["fallback_used"] is False


def test_pdf_loader_rejects_converter_and_parsers_together() -> None:
    with pytest.raises(ValueError, match="converter and parsers"):
        PdfLoader(converter=lambda _: "text", parsers=[StubParser("parser", text="text")])


def test_pdf_loader_reports_dependency_install_hint(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    parsers = [
        StubParser("one", error=PdfParserDependencyError("missing")),
        StubParser("two", error=PdfParserDependencyError("missing")),
    ]

    with pytest.raises(PdfLoaderError, match=r"agent-mini\[pdf\]"):
        PdfLoader(parsers=parsers).load(pdf_path)


def test_pdf_loader_reports_normalized_attempt_order_without_raw_error(tmp_path: Path) -> None:
    pdf_path = tmp_path / "broken.pdf"
    pdf_path.write_bytes(b"fake")
    parsers = [
        StubParser("one", error=PdfParserConversionError("secret-one")),
        StubParser("two", error=PdfParserConversionError("secret-two")),
    ]

    with pytest.raises(PdfLoaderError) as exc_info:
        PdfLoader(parsers=parsers).load(pdf_path)

    message = str(exc_info.value)
    assert "one=parser_error, two=parser_error" in message
    assert "secret-one" not in message
    assert "secret-two" not in message


def test_pdf_loader_reports_ocr_hint_when_all_text_is_unusable(tmp_path: Path) -> None:
    pdf_path = tmp_path / "scan.pdf"
    pdf_path.write_bytes(b"fake")

    with pytest.raises(PdfLoaderError, match="OCR"):
        PdfLoader(parsers=[StubParser("one", text=""), StubParser("two", text="---")]).load(
            pdf_path
        )


def test_pdf_loader_attaches_normalized_image_captions(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(
        converter=lambda _: "第一页\f第二页",
        image_caption_extractor=lambda _: [
            {
                "image_id": "img-2",
                "page": 2,
                "source_ref": "images/2.png",
                "caption": "第二页流程图",
                "provider": "stub",
                "confidence": 0.9,
            }
        ],
    ).load(pdf_path)

    assert document.metadata["image_captions"] == [
        {
            "image_id": "img-2",
            "page": 2,
            "source_ref": "images/2.png",
            "caption": "第二页流程图",
            "provider": "stub",
            "confidence": 0.9,
        }
    ]


def test_pdf_loader_uses_empty_image_captions_without_extractor(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")

    document = PdfLoader(converter=lambda _: "正文").load(pdf_path)

    assert document.metadata["image_captions"] == []


def test_pdf_loader_keeps_text_when_legacy_image_caption_extractor_fails(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    original = RuntimeError("provider secret")

    def failing_extractor(_: Path) -> list[object]:
        raise original

    document = PdfLoader(
        converter=lambda _: "正文",
        image_caption_extractor=failing_extractor,
    ).load(pdf_path)

    assert "正文" in document.text
    assert document.metadata["image_captions"] == []
    assert document.metadata["image_caption_report"] == {
        "enabled": True,
        "discovered": 0,
        "eligible": 0,
        "unique_requests": 0,
        "succeeded": 0,
        "failed": 0,
        "skipped": 0,
        "reasons": {"extractor_error": 1},
    }
    assert "provider secret" not in repr(document.metadata)


def test_pdf_loader_attaches_caption_service_report_without_changing_captions(
    tmp_path: Path,
) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    result = ImageCaptionExtractionResult(
        captions=(
            ImageCaption(
                image_id="sha256:digest",
                page=1,
                source_ref="pdf://page/1/image/1",
                caption="第一页架构图",
                provider="recording:test",
            ),
        ),
        report=ImageCaptionExtractionReport(
            enabled=True,
            discovered=1,
            eligible=1,
            unique_requests=1,
            succeeded=1,
            failed=0,
            skipped=0,
            reasons={},
        ),
    )

    document = PdfLoader(
        converter=lambda _: "正文",
        image_caption_extractor=lambda _: result,
    ).load(pdf_path)

    assert document.metadata["image_captions"] == [result.captions[0].to_dict()]
    assert document.metadata["image_caption_report"] == result.report.to_dict()


def test_recursive_splitter_keeps_only_captions_for_the_chunk_page(
    tmp_path: Path,
) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    document = PdfLoader(
        converter=lambda _: "第一页\f第二页",
        image_caption_extractor=lambda _: [
            {
                "image_id": "img-2",
                "page": 2,
                "source_ref": "images/2.png",
                "caption": "第二页流程图",
            }
        ],
    ).load(pdf_path)

    chunks = RecursiveSplitter(chunk_size=23, chunk_overlap=0).split(document)

    assert all(
        chunk.metadata["image_captions"] == [] for chunk in chunks if chunk.metadata["page"] != "2"
    )
    page_two_chunks = [chunk for chunk in chunks if chunk.metadata["page"] == "2"]
    assert page_two_chunks
    assert page_two_chunks[0].metadata["image_captions"][0]["image_id"] == "img-2"


def test_recursive_splitter_assigns_first_page_marker_inside_title_chunk(tmp_path: Path) -> None:
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"fake")
    document = PdfLoader(
        converter=lambda _: "第一页正文",
        image_caption_extractor=lambda _: [
            {
                "image_id": "img-1",
                "page": 1,
                "source_ref": "images/1.png",
                "caption": "第一页架构图",
            }
        ],
    ).load(pdf_path)

    chunks = RecursiveSplitter().split(document)

    assert chunks[0].metadata["page"] == "1"
    assert chunks[0].metadata["image_captions"][0]["image_id"] == "img-1"
