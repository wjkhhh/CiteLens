# 功能：验证 PDF 图片说明编排的限制、去重、报告和安全降级语义。
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from agent_mini.ingestion.image_caption_service import PdfImageCaptionService
from agent_mini.ingestion.pdf_images import ExtractedPdfImage
from agent_mini.libs.http import JsonHttpError


class StaticExtractor:
    def __init__(
        self,
        images: Sequence[ExtractedPdfImage] = (),
        *,
        error: Exception | None = None,
    ) -> None:
        self.images = tuple(images)
        self.error = error

    def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]:
        if self.error is not None:
            raise self.error
        return self.images


class RecordingCaptioner:
    provider_name = "recording:test"

    def __init__(self, caption: str = "流程图", *, error: Exception | None = None) -> None:
        self.caption = caption
        self.error = error
        self.requests: list[tuple[bytes, str]] = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    def caption_image(self, content: bytes, mime_type: str) -> str:
        self.requests.append((content, mime_type))
        if self.error is not None:
            raise self.error
        return self.caption


def _image(
    image_index: int,
    *,
    page: int = 1,
    width: int = 128,
    height: int = 128,
    mime_type: str = "image/png",
    content: bytes | None = None,
) -> ExtractedPdfImage:
    resolved_content = content if content is not None else f"image-{image_index}".encode()
    return ExtractedPdfImage(
        page=page,
        image_index=image_index,
        width=width,
        height=height,
        mime_type=mime_type,
        content=resolved_content,
        sha256=f"digest-{image_index}",
        source_ref=f"pdf://page/{page}/image/{image_index}",
    )


def _service(
    images: Sequence[ExtractedPdfImage],
    captioner: RecordingCaptioner,
    *,
    max_images_per_pdf: int = 20,
) -> PdfImageCaptionService:
    return PdfImageCaptionService(
        extractor=StaticExtractor(images),
        captioner=captioner,
        max_images_per_pdf=max_images_per_pdf,
        min_width=64,
        min_height=64,
        max_image_bytes=4194304,
    )


def test_caption_service_deduplicates_bytes_but_preserves_page_references() -> None:
    image = _image(1, content=b"same-image")
    duplicate = replace(image, page=2, source_ref="pdf://page/2/image/1")
    captioner = RecordingCaptioner("同一张流程图")

    result = _service((duplicate, image), captioner).extract(Path("document.pdf"))

    assert captioner.calls == 1
    assert [caption.page for caption in result.captions] == [1, 2]
    assert [caption.source_ref for caption in result.captions] == [
        "pdf://page/1/image/1",
        "pdf://page/2/image/1",
    ]
    assert all(caption.image_id == "sha256:digest-1" for caption in result.captions)
    assert all(caption.caption == "同一张流程图" for caption in result.captions)
    assert all(caption.provider == "recording:test" for caption in result.captions)
    assert result.report.unique_requests == 1
    assert result.report.succeeded == 2
    assert result.report.to_dict() == {
        "enabled": True,
        "discovered": 2,
        "eligible": 2,
        "unique_requests": 1,
        "succeeded": 2,
        "failed": 0,
        "skipped": 0,
        "reasons": {},
    }


def test_caption_service_preserves_numeric_image_order_after_deduplication() -> None:
    first = _image(1, content=b"same-image")
    second = _image(2, content=b"other-image")
    tenth = replace(
        _image(10, content=b"same-image"),
        sha256=first.sha256,
    )

    result = _service((tenth, second, first), RecordingCaptioner()).extract(Path("document.pdf"))

    assert [caption.source_ref for caption in result.captions] == [
        "pdf://page/1/image/1",
        "pdf://page/1/image/2",
        "pdf://page/1/image/10",
    ]


def test_caption_service_filters_before_applying_reference_limit() -> None:
    too_small = _image(1, width=63)
    eligible = tuple(_image(index) for index in range(2, 23))
    captioner = RecordingCaptioner()

    result = _service((too_small, *eligible), captioner).extract(Path("document.pdf"))

    assert captioner.calls == 20
    assert len(result.captions) == 20
    assert result.report.discovered == 22
    assert result.report.eligible == 20
    assert result.report.skipped == 2
    assert result.report.reasons == {"too_small": 1, "limit_reached": 1}


@pytest.mark.parametrize(
    ("image", "reason"),
    [
        (_image(1, width=63), "too_small"),
        (_image(1, content=b"x" * 4194305), "too_large"),
        (_image(1, mime_type="image/webp"), "unsupported_format"),
    ],
)
def test_caption_service_skips_ineligible_image_without_provider_call(
    image: ExtractedPdfImage,
    reason: str,
) -> None:
    captioner = RecordingCaptioner()

    result = _service((image,), captioner).extract(Path("document.pdf"))

    assert result.captions == ()
    assert captioner.calls == 0
    assert result.report.eligible == 0
    assert result.report.skipped == 1
    assert result.report.reasons == {reason: 1}


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError("sentinel-timeout-secret"), "timeout"),
        (
            JsonHttpError(reason="http_error", host="safe.example", status_code=503),
            "http_error",
        ),
        (JsonHttpError(reason="url_error", host="safe.example"), "network_error"),
        (ValueError("sentinel-invalid-secret"), "invalid_response"),
        (RuntimeError("sentinel-provider-secret"), "provider_error"),
    ],
)
def test_caption_service_classifies_provider_failure_without_exception_text(
    error: Exception,
    reason: str,
) -> None:
    result = _service((_image(1),), RecordingCaptioner(error=error)).extract(Path("document.pdf"))

    assert result.captions == ()
    assert result.report.unique_requests == 1
    assert result.report.failed == 1
    assert result.report.reasons == {reason: 1}
    assert "sentinel" not in repr(result.report.to_dict())


def test_caption_service_reuses_provider_failure_for_duplicate_references() -> None:
    image = _image(1, content=b"same-image")
    duplicate = replace(image, page=2, source_ref="pdf://page/2/image/1")
    captioner = RecordingCaptioner(error=TimeoutError("sentinel-timeout-secret"))

    result = _service((image, duplicate), captioner).extract(Path("document.pdf"))

    assert captioner.calls == 1
    assert result.report.unique_requests == 1
    assert result.report.failed == 1
    assert result.report.reasons == {"timeout": 1}


def test_caption_service_reports_extractor_failure_without_exception_text() -> None:
    service = PdfImageCaptionService(
        extractor=StaticExtractor(error=RuntimeError("sentinel-extractor-secret")),
        captioner=RecordingCaptioner(),
        max_images_per_pdf=20,
        min_width=64,
        min_height=64,
        max_image_bytes=4194304,
    )

    result = service.extract(Path("document.pdf"))

    assert result.captions == ()
    assert result.report.to_dict() == {
        "enabled": True,
        "discovered": 0,
        "eligible": 0,
        "unique_requests": 0,
        "succeeded": 0,
        "failed": 0,
        "skipped": 0,
        "reasons": {"extractor_error": 1},
    }
    assert "sentinel" not in repr(result.report.to_dict())
