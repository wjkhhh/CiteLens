# 功能：验证视觉 Caption 工程基线的事实覆盖、延迟、usage 汇总和响应正文隔离。
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_mini.ingestion.pdf_images import ExtractedPdfImage
from agent_mini.libs.vision.openai_compatible import VisionCaptionResult


class FakeExtractor:
    def __init__(self, images: tuple[ExtractedPdfImage, ...]) -> None:
        self.images = images

    def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]:
        assert path.name == "sample.pdf"
        return self.images


class FakeCaptioner:
    provider_name = "fake-vision"

    def __init__(self, results: list[VisionCaptionResult | Exception]) -> None:
        self.results = results

    def caption_image_with_usage(self, content: bytes, mime_type: str) -> VisionCaptionResult:
        assert content in {b"flow", b"bar"}
        assert mime_type == "image/png"
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def _image(*, index: int, content: bytes, page: int = 1) -> ExtractedPdfImage:
    return ExtractedPdfImage(
        page=page,
        image_index=index,
        width=400,
        height=250,
        mime_type="image/png",
        content=content,
        sha256=f"digest-{index}",
        source_ref=f"pdf://page/{page}/image/{index}",
    )


def test_load_vision_golden_cases_reads_valid_jsonl(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import (
        VisionBaselineCase,
        load_vision_golden_cases,
    )

    (tmp_path / "document.pdf").write_bytes(b"%PDF fixture")
    golden_path = tmp_path / "vision.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "case_id": "chart-flow",
                "filename": "document.pdf",
                "page": 2,
                "image_index": 1,
                "concept_groups": [["流程图", "流程"], ["箭头", "连线"]],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    cases = load_vision_golden_cases(golden_path, source_dir=tmp_path)

    assert cases == (
        VisionBaselineCase(
            case_id="chart-flow",
            filename="document.pdf",
            page=2,
            image_index=1,
            concept_groups=(("流程图", "流程"), ("箭头", "连线")),
        ),
    )


def test_load_vision_golden_cases_rejects_filename_outside_source_dir(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import load_vision_golden_cases

    source_dir = tmp_path / "fixtures"
    source_dir.mkdir()
    (tmp_path / "outside.pdf").write_bytes(b"%PDF outside")
    golden_path = tmp_path / "vision.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "case_id": "escape",
                "filename": "../outside.pdf",
                "page": 1,
                "image_index": 1,
                "concept_groups": [["外部"]],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="filename"):
        load_vision_golden_cases(golden_path, source_dir=source_dir)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "case_id": " ",
            "filename": "document.pdf",
            "page": 1,
            "image_index": 1,
            "concept_groups": [["图表"]],
        },
        {
            "case_id": "case",
            "filename": "",
            "page": 1,
            "image_index": 1,
            "concept_groups": [["图表"]],
        },
        {
            "case_id": "case",
            "filename": "document.pdf",
            "page": 0,
            "image_index": 1,
            "concept_groups": [["图表"]],
        },
        {
            "case_id": "case",
            "filename": "document.pdf",
            "page": 1,
            "image_index": True,
            "concept_groups": [["图表"]],
        },
        {
            "case_id": "case",
            "filename": "document.pdf",
            "page": 1,
            "image_index": 1,
            "concept_groups": [],
        },
        {
            "case_id": "case",
            "filename": "document.pdf",
            "page": 1,
            "image_index": 1,
            "concept_groups": [[""]],
        },
    ],
)
def test_load_vision_golden_cases_rejects_invalid_fields(tmp_path, payload) -> None:
    from agent_mini.evaluation.vision_caption import load_vision_golden_cases

    (tmp_path / "document.pdf").write_bytes(b"%PDF fixture")
    golden_path = tmp_path / "vision.jsonl"
    golden_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="line 1"):
        load_vision_golden_cases(golden_path, source_dir=tmp_path)


def test_load_vision_golden_cases_rejects_duplicate_case_ids(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import load_vision_golden_cases

    (tmp_path / "document.pdf").write_bytes(b"%PDF fixture")
    payload = {
        "case_id": "duplicate",
        "filename": "document.pdf",
        "page": 1,
        "image_index": 1,
        "concept_groups": [["图表"]],
    }
    golden_path = tmp_path / "vision.jsonl"
    golden_path.write_text(
        "\n".join(json.dumps(payload, ensure_ascii=False) for _ in range(2)),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate"):
        load_vision_golden_cases(golden_path, source_dir=tmp_path)


def test_vision_baseline_aggregates_quality_latency_and_usage_without_captions(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import (
        VisionBaselineCase,
        evaluate_vision_caption_baseline,
    )

    (tmp_path / "sample.pdf").write_bytes(b"%PDF fixture")
    cases = (
        VisionBaselineCase(
            case_id="flow",
            filename="sample.pdf",
            page=1,
            image_index=1,
            concept_groups=(("流程图", "流程"), ("矩形", "模块"), ("箭头", "连线")),
        ),
        VisionBaselineCase(
            case_id="bar",
            filename="sample.pdf",
            page=1,
            image_index=2,
            concept_groups=(("柱状图", "柱形图"), ("彩色", "多种颜色")),
        ),
    )
    captioner = FakeCaptioner(
        [
            VisionCaptionResult("流程图由矩形模块和箭头连接", 10, 2, 12),
            VisionCaptionResult("一张柱状图", None, None, None),
        ]
    )
    clock = iter((0.0, 0.1, 1.0, 1.3)).__next__

    result = evaluate_vision_caption_baseline(
        source_dir=tmp_path,
        cases=cases,
        extractor=FakeExtractor(
            (_image(index=1, content=b"flow"), _image(index=2, content=b"bar"))
        ),
        captioner=captioner,
        clock=clock,
    )

    assert result.to_dict() == {
        "image_count": 2,
        "request_count": 2,
        "successful": 2,
        "failed": 0,
        "success_rate": 1.0,
        "concept_groups_hit": 4,
        "concept_groups_total": 5,
        "concept_coverage": 0.8,
        "complete_cases": 1,
        "case_pass_rate": 0.5,
        "latency_ms": {"mean": 200.0, "p50": 100.0, "p95": 300.0, "max": 300.0},
        "usage": {
            "reported_requests": 1,
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "total_tokens": 12,
        },
        "cases": [
            {
                "case_id": "flow",
                "success": True,
                "concept_groups_hit": 3,
                "concept_groups_total": 3,
                "complete": True,
                "latency_ms": 100.0,
                "usage_reported": True,
            },
            {
                "case_id": "bar",
                "success": True,
                "concept_groups_hit": 1,
                "concept_groups_total": 2,
                "complete": False,
                "latency_ms": 300.0,
                "usage_reported": False,
            },
        ],
    }
    encoded = json.dumps(result.to_dict(), ensure_ascii=False)
    assert "流程图由矩形模块和箭头连接" not in encoded
    assert "一张柱状图" not in encoded


def test_vision_baseline_continues_after_provider_failure_without_leaking_error(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import (
        VisionBaselineCase,
        evaluate_vision_caption_baseline,
    )

    (tmp_path / "sample.pdf").write_bytes(b"%PDF fixture")
    cases = (
        VisionBaselineCase("flow", "sample.pdf", 1, 1, (("流程图",),)),
        VisionBaselineCase("bar", "sample.pdf", 1, 2, (("柱状图",),)),
    )
    captioner = FakeCaptioner(
        [
            RuntimeError("SECRET_PROVIDER_RESPONSE Authorization Bearer hidden"),
            VisionCaptionResult("柱状图", 8, 2, 10),
        ]
    )
    clock = iter((0.0, 0.2, 1.0, 1.1)).__next__

    result = evaluate_vision_caption_baseline(
        source_dir=tmp_path,
        cases=cases,
        extractor=FakeExtractor(
            (_image(index=1, content=b"flow"), _image(index=2, content=b"bar"))
        ),
        captioner=captioner,
        clock=clock,
    ).to_dict()

    assert result["request_count"] == 2
    assert result["successful"] == 1
    assert result["failed"] == 1
    assert result["success_rate"] == 0.5
    assert result["cases"][0] == {
        "case_id": "flow",
        "success": False,
        "concept_groups_hit": 0,
        "concept_groups_total": 1,
        "complete": False,
        "latency_ms": 200.0,
        "usage_reported": False,
        "reason": "provider_error",
    }
    assert result["cases"][1]["success"] is True
    assert "SECRET_PROVIDER_RESPONSE" not in json.dumps(result)
    assert "Authorization" not in json.dumps(result)


def test_default_vision_baseline_cases_cover_all_nine_fixture_images(tmp_path) -> None:
    from agent_mini.evaluation.vision_caption import (
        DEFAULT_VISION_BASELINE_CASES,
        evaluate_vision_caption_baseline,
    )

    image_specs = {
        "project_overview.pdf": ((4, "design"), (5, "project")),
        "chinese_table_chart_doc.pdf": ((2, "flow"), (3, "bar"), (5, "pie")),
        "complex_technical_doc.pdf": ((4, "blue"), (5, "green"), (7, "coral")),
        "with_images.pdf": ((1, "lightblue"),),
    }
    captions = {
        b"design": "一张设计思维示意图",
        b"project": "项目介绍页面",
        b"flow": "由彩色矩形模块和连线组成的流程图",
        b"bar": "多根彩色柱子的柱状图",
        b"pie": "圆形饼图分成多个扇形区域",
        b"blue": "蓝色背景上有矩形边框和圆形",
        b"green": "绿色背景上有矩形边框和圆形",
        b"coral": "橙红色背景上有矩形边框和圆形",
        b"lightblue": "浅蓝色矩形色块",
    }
    for filename in image_specs:
        (tmp_path / filename).write_bytes(b"%PDF fixture")

    class FixtureExtractor:
        def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]:
            assert path.is_file()
            return tuple(
                _image(page=page, index=1, content=content.encode())
                for page, content in image_specs[path.name]
            )

    class FixtureCaptioner:
        def caption_image_with_usage(self, content: bytes, mime_type: str) -> VisionCaptionResult:
            assert mime_type == "image/png"
            return VisionCaptionResult(captions[content], 10, 2, 12)

    ticks = (value / 10 for value in range(18)).__next__
    result = evaluate_vision_caption_baseline(
        source_dir=tmp_path,
        cases=DEFAULT_VISION_BASELINE_CASES,
        extractor=FixtureExtractor(),
        captioner=FixtureCaptioner(),
        clock=ticks,
    ).to_dict()

    assert result["image_count"] == 9
    assert result["request_count"] == 9
    assert result["successful"] == 9
    assert result["concept_coverage"] == 1.0
    assert result["case_pass_rate"] == 1.0
    assert result["usage"] == {
        "reported_requests": 9,
        "prompt_tokens": 90,
        "completion_tokens": 18,
        "total_tokens": 108,
    }
