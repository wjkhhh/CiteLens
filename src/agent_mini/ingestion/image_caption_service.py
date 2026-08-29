# 功能：编排 PDF 图片过滤、去重、视觉说明请求与安全降级报告。
"""Best-effort PDF image caption orchestration."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from agent_mini.core.types import ImageCaption
from agent_mini.ingestion.pdf_images import ExtractedPdfImage
from agent_mini.libs.http import JsonHttpError

_SUPPORTED_MIME_TYPES = frozenset({"image/jpeg", "image/png"})
_INVALID_RESPONSE_REASONS = frozenset({"invalid_json", "empty_response", "non_object_response"})


class PdfImageExtractor(Protocol):
    """Extracts in-memory images from one PDF."""

    def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]: ...


class VisionCaptioner(Protocol):
    """Captions one in-memory image."""

    provider_name: str

    def caption_image(self, content: bytes, mime_type: str) -> str: ...


@dataclass(frozen=True)
class ImageCaptionExtractionReport:
    """Safe counters and reason codes for one PDF caption attempt."""

    enabled: bool
    discovered: int
    eligible: int
    unique_requests: int
    succeeded: int
    failed: int
    skipped: int
    reasons: Mapping[str, int]

    def to_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "discovered": self.discovered,
            "eligible": self.eligible,
            "unique_requests": self.unique_requests,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "skipped": self.skipped,
            "reasons": dict(self.reasons),
        }


@dataclass(frozen=True)
class ImageCaptionExtractionResult:
    """Successful captions plus their safe extraction report."""

    captions: tuple[ImageCaption, ...]
    report: ImageCaptionExtractionReport


class PdfImageCaptionService:
    """Caption eligible PDF image references while deduplicating image bytes."""

    def __init__(
        self,
        *,
        extractor: PdfImageExtractor,
        captioner: VisionCaptioner,
        max_images_per_pdf: int,
        min_width: int,
        min_height: int,
        max_image_bytes: int,
    ) -> None:
        limits = (max_images_per_pdf, min_width, min_height, max_image_bytes)
        if any(value <= 0 for value in limits):
            raise ValueError("PDF image caption limits must be positive.")
        self.extractor = extractor
        self.captioner = captioner
        self.max_images_per_pdf = max_images_per_pdf
        self.min_width = min_width
        self.min_height = min_height
        self.max_image_bytes = max_image_bytes

    def extract(self, path: Path) -> ImageCaptionExtractionResult:
        try:
            discovered_images = tuple(
                sorted(self.extractor.extract(path), key=lambda item: (item.page, item.image_index))
            )
        except Exception:
            return _empty_result(reasons={"extractor_error": 1})

        reasons: Counter[str] = Counter()
        eligible_images: list[ExtractedPdfImage] = []
        for image in discovered_images:
            skip_reason = self._skip_reason(image)
            if skip_reason is not None:
                reasons[skip_reason] += 1
                continue
            if len(eligible_images) >= self.max_images_per_pdf:
                reasons["limit_reached"] += 1
                continue
            eligible_images.append(image)

        grouped: dict[str, list[ExtractedPdfImage]] = {}
        for image in eligible_images:
            grouped.setdefault(image.sha256, []).append(image)

        captions: list[tuple[int, int, ImageCaption]] = []
        failed = 0
        for digest, references in grouped.items():
            representative = references[0]
            try:
                caption_text = self.captioner.caption_image(
                    representative.content,
                    representative.mime_type,
                )
                if not isinstance(caption_text, str) or not caption_text.strip():
                    raise ValueError("Caption response is empty.")
            except Exception as exc:
                reason = _provider_failure_reason(exc)
                reasons[reason] += 1
                failed += 1
                continue

            for image in references:
                captions.append(
                    (
                        image.page,
                        image.image_index,
                        ImageCaption(
                            image_id=f"sha256:{digest}",
                            page=image.page,
                            source_ref=image.source_ref,
                            caption=caption_text.strip(),
                            provider=self.captioner.provider_name,
                            confidence=None,
                        ),
                    )
                )

        captions.sort(key=lambda item: (item[0], item[1]))
        skipped = len(discovered_images) - len(eligible_images)
        report = ImageCaptionExtractionReport(
            enabled=True,
            discovered=len(discovered_images),
            eligible=len(eligible_images),
            unique_requests=len(grouped),
            succeeded=len(captions),
            failed=failed,
            skipped=skipped,
            reasons=dict(reasons),
        )
        return ImageCaptionExtractionResult(
            captions=tuple(caption for _, _, caption in captions),
            report=report,
        )

    def _skip_reason(self, image: ExtractedPdfImage) -> str | None:
        if image.mime_type not in _SUPPORTED_MIME_TYPES:
            return "unsupported_format"
        if image.width < self.min_width or image.height < self.min_height:
            return "too_small"
        if len(image.content) > self.max_image_bytes:
            return "too_large"
        return None


def _provider_failure_reason(exc: Exception) -> str:
    if isinstance(exc, JsonHttpError):
        if exc.reason == "timeout":
            return "timeout"
        if exc.reason == "http_error":
            return "http_error"
        if exc.reason == "url_error":
            return "network_error"
        if exc.reason in _INVALID_RESPONSE_REASONS:
            return "invalid_response"
        return "provider_error"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ConnectionError):
        return "network_error"
    if isinstance(exc, ValueError):
        return "invalid_response"
    return "provider_error"


def _empty_result(*, reasons: Mapping[str, int]) -> ImageCaptionExtractionResult:
    return ImageCaptionExtractionResult(
        captions=(),
        report=ImageCaptionExtractionReport(
            enabled=True,
            discovered=0,
            eligible=0,
            unique_requests=0,
            succeeded=0,
            failed=0,
            skipped=0,
            reasons=dict(reasons),
        ),
    )
