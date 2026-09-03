# 功能：对受控图片样本的视觉 Caption 进行确定性概念覆盖、延迟和 usage 汇总。
"""Deterministic engineering baseline for vision captions."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Protocol

from agent_mini.ingestion.pdf_images import ExtractedPdfImage
from agent_mini.libs.vision.openai_compatible import VisionCaptionResult


class VisionBaselineExtractor(Protocol):
    def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]: ...


class VisionBaselineCaptioner(Protocol):
    def caption_image_with_usage(self, content: bytes, mime_type: str) -> VisionCaptionResult: ...


@dataclass(frozen=True)
class VisionBaselineCase:
    case_id: str
    filename: str
    page: int
    image_index: int
    concept_groups: tuple[tuple[str, ...], ...]


DEFAULT_VISION_BASELINE_CASES: tuple[VisionBaselineCase, ...] = (
    VisionBaselineCase(
        "overview-design-thinking",
        "project_overview.pdf",
        4,
        1,
        (("设计思维", "设计思考", "设计"),),
    ),
    VisionBaselineCase(
        "overview-project-intro",
        "project_overview.pdf",
        5,
        1,
        (("项目介绍", "项目"),),
    ),
    VisionBaselineCase(
        "chart-flow",
        "chinese_table_chart_doc.pdf",
        2,
        1,
        (("流程图", "流程"), ("矩形", "方框", "模块"), ("连线", "箭头")),
    ),
    VisionBaselineCase(
        "chart-bar",
        "chinese_table_chart_doc.pdf",
        3,
        1,
        (("柱状图", "柱形图", "柱子"), ("彩色", "多种颜色", "多色")),
    ),
    VisionBaselineCase(
        "chart-pie",
        "chinese_table_chart_doc.pdf",
        5,
        1,
        (("饼图", "饼状图"), ("扇形", "分区", "区域")),
    ),
    VisionBaselineCase(
        "complex-blue",
        "complex_technical_doc.pdf",
        4,
        1,
        (("蓝色", "steelblue"), ("矩形", "边框"), ("圆形", "椭圆")),
    ),
    VisionBaselineCase(
        "complex-green",
        "complex_technical_doc.pdf",
        5,
        1,
        (("绿色", "seagreen"), ("矩形", "边框"), ("圆形", "椭圆")),
    ),
    VisionBaselineCase(
        "complex-coral",
        "complex_technical_doc.pdf",
        7,
        1,
        (("橙红", "珊瑚", "coral"), ("矩形", "边框"), ("圆形", "椭圆")),
    ),
    VisionBaselineCase(
        "with-images-lightblue",
        "with_images.pdf",
        1,
        1,
        (("浅蓝", "light blue", "淡蓝"), ("矩形", "色块", "纯色")),
    ),
)


def load_vision_golden_cases(
    path: str | Path,
    *,
    source_dir: str | Path,
) -> tuple[VisionBaselineCase, ...]:
    root = Path(source_dir).resolve()
    cases: list[VisionBaselineCase] = []
    case_ids: set[str] = set()
    for line_number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip():
            continue
        payload = json.loads(line)
        case = _vision_case_from_payload(payload, line_number=line_number, root=root)
        if case.case_id in case_ids:
            raise ValueError(f"Vision golden contains duplicate case_id on line {line_number}.")
        case_ids.add(case.case_id)
        cases.append(case)
    return tuple(cases)


def _vision_case_from_payload(
    payload: object,
    *,
    line_number: int,
    root: Path,
) -> VisionBaselineCase:
    if not isinstance(payload, dict):
        raise ValueError(f"Vision golden line {line_number} must be an object.")
    case_id = payload.get("case_id")
    filename = payload.get("filename")
    page = payload.get("page")
    image_index = payload.get("image_index")
    concept_groups = payload.get("concept_groups")
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError(f"Vision golden line {line_number} has invalid case_id.")
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError(f"Vision golden line {line_number} has invalid filename.")
    if not isinstance(page, int) or isinstance(page, bool) or page <= 0:
        raise ValueError(f"Vision golden line {line_number} has invalid page.")
    if not isinstance(image_index, int) or isinstance(image_index, bool) or image_index <= 0:
        raise ValueError(f"Vision golden line {line_number} has invalid image_index.")
    if not isinstance(concept_groups, list) or not concept_groups:
        raise ValueError(f"Vision golden line {line_number} has invalid concept_groups.")
    normalized_groups: list[tuple[str, ...]] = []
    for group in concept_groups:
        if (
            not isinstance(group, list)
            or not group
            or any(not isinstance(term, str) or not term.strip() for term in group)
        ):
            raise ValueError(f"Vision golden line {line_number} has invalid concept_groups.")
        normalized_groups.append(tuple(term.strip() for term in group))
    normalized_filename = filename.strip()
    candidate = (root / normalized_filename).resolve()
    if Path(normalized_filename).is_absolute() or not candidate.is_relative_to(root):
        raise ValueError(f"Vision golden line {line_number} has invalid filename.")
    return VisionBaselineCase(
        case_id=case_id.strip(),
        filename=normalized_filename,
        page=page,
        image_index=image_index,
        concept_groups=tuple(normalized_groups),
    )


@dataclass(frozen=True)
class VisionBaselineCaseResult:
    case_id: str
    success: bool
    concept_groups_hit: int
    concept_groups_total: int
    complete: bool
    latency_ms: float
    usage_reported: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "case_id": self.case_id,
            "success": self.success,
            "concept_groups_hit": self.concept_groups_hit,
            "concept_groups_total": self.concept_groups_total,
            "complete": self.complete,
            "latency_ms": round(self.latency_ms, 3),
            "usage_reported": self.usage_reported,
        }
        if self.reason is not None:
            result["reason"] = self.reason
        return result


@dataclass(frozen=True)
class VisionCaptionBaselineResult:
    image_count: int
    request_count: int
    successful: int
    failed: int
    concept_groups_hit: int
    concept_groups_total: int
    complete_cases: int
    latencies_ms: tuple[float, ...]
    usage_reported_requests: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cases: tuple[VisionBaselineCaseResult, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "image_count": self.image_count,
            "request_count": self.request_count,
            "successful": self.successful,
            "failed": self.failed,
            "success_rate": _ratio(self.successful, self.image_count),
            "concept_groups_hit": self.concept_groups_hit,
            "concept_groups_total": self.concept_groups_total,
            "concept_coverage": _ratio(
                self.concept_groups_hit,
                self.concept_groups_total,
            ),
            "complete_cases": self.complete_cases,
            "case_pass_rate": _ratio(self.complete_cases, self.image_count),
            "latency_ms": {
                "mean": round(mean(self.latencies_ms), 3),
                "p50": round(_nearest_rank(self.latencies_ms, 0.5), 3),
                "p95": round(_nearest_rank(self.latencies_ms, 0.95), 3),
                "max": round(max(self.latencies_ms), 3),
            },
            "usage": {
                "reported_requests": self.usage_reported_requests,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
            },
            "cases": [case.to_dict() for case in self.cases],
        }


def evaluate_vision_caption_baseline(
    *,
    source_dir: str | Path,
    cases: Sequence[VisionBaselineCase],
    extractor: VisionBaselineExtractor,
    captioner: VisionBaselineCaptioner,
    clock: Callable[[], float] = time.perf_counter,
) -> VisionCaptionBaselineResult:
    root = Path(source_dir).resolve()
    images: dict[tuple[str, int, int], ExtractedPdfImage] = {}
    for filename in dict.fromkeys(case.filename for case in cases):
        path = root / filename
        for image in extractor.extract(path):
            images[(filename, image.page, image.image_index)] = image

    case_results: list[VisionBaselineCaseResult] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    usage_reported_requests = 0
    for case in cases:
        image = images[(case.filename, case.page, case.image_index)]
        started = clock()
        try:
            caption_result = captioner.caption_image_with_usage(image.content, image.mime_type)
        except Exception:
            case_results.append(
                VisionBaselineCaseResult(
                    case_id=case.case_id,
                    success=False,
                    concept_groups_hit=0,
                    concept_groups_total=len(case.concept_groups),
                    complete=False,
                    latency_ms=(clock() - started) * 1000,
                    usage_reported=False,
                    reason="provider_error",
                )
            )
            continue
        latency_ms = (clock() - started) * 1000
        normalized_caption = caption_result.caption.casefold()
        groups_hit = sum(
            any(term.casefold() in normalized_caption for term in alternatives)
            for alternatives in case.concept_groups
        )
        usage_reported = caption_result.total_tokens is not None
        if usage_reported:
            usage_reported_requests += 1
        prompt_tokens += caption_result.prompt_tokens or 0
        completion_tokens += caption_result.completion_tokens or 0
        total_tokens += caption_result.total_tokens or 0
        case_results.append(
            VisionBaselineCaseResult(
                case_id=case.case_id,
                success=True,
                concept_groups_hit=groups_hit,
                concept_groups_total=len(case.concept_groups),
                complete=groups_hit == len(case.concept_groups),
                latency_ms=latency_ms,
                usage_reported=usage_reported,
            )
        )

    latencies = tuple(case.latency_ms for case in case_results)
    concept_groups_hit = sum(case.concept_groups_hit for case in case_results)
    concept_groups_total = sum(case.concept_groups_total for case in case_results)
    successful = sum(case.success for case in case_results)
    complete_cases = sum(case.complete for case in case_results)
    return VisionCaptionBaselineResult(
        image_count=len(case_results),
        request_count=len(case_results),
        successful=successful,
        failed=len(case_results) - successful,
        concept_groups_hit=concept_groups_hit,
        concept_groups_total=concept_groups_total,
        complete_cases=complete_cases,
        latencies_ms=latencies,
        usage_reported_requests=usage_reported_requests,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        cases=tuple(case_results),
    )


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _nearest_rank(values: Sequence[float], quantile: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]
