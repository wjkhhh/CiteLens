# 功能：验证图片说明规范化、页码关联、配置和检索文本增强边界。
from __future__ import annotations

from dataclasses import replace

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import Chunk, ImageCaption
from agent_mini.ingestion.image_captions import (
    build_index_text,
    captions_for_chunk,
    normalize_image_captions,
)


def test_normalizes_captions_and_selects_matching_page() -> None:
    captions = normalize_image_captions(
        [
            {
                "image_id": " img-1 ",
                "page": 2,
                "source_ref": " p2-img1 ",
                "caption": " 架构图 ",
                "provider": " manual ",
                "confidence": "0.9",
                "ignored": "value",
            }
        ]
    )

    assert captions == (ImageCaption("img-1", 2, "p2-img1", "架构图", "manual", 0.9),)
    assert captions_for_chunk({"page": "2", "image_captions": [captions[0].to_dict()]}) == captions
    assert captions_for_chunk({"page": "3", "image_captions": [captions[0].to_dict()]}) == ()


@pytest.mark.parametrize("missing_key", ["image_id", "source_ref", "caption"])
def test_rejects_missing_required_caption_fields(missing_key: str) -> None:
    payload = {"image_id": "img-1", "source_ref": "p1", "caption": "图"}
    del payload[missing_key]

    with pytest.raises(ValueError, match=missing_key):
        normalize_image_captions([payload])


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_rejects_out_of_range_caption_confidence(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence"):
        normalize_image_captions(
            [
                {
                    "image_id": "img-1",
                    "source_ref": "p1",
                    "caption": "图",
                    "confidence": confidence,
                }
            ]
        )


def test_image_caption_settings_default_and_environment_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings.load(path="missing-settings.yaml")
    assert settings.image_captions_include_in_retrieval is False
    assert settings.image_caption_max_chars == 500

    monkeypatch.setenv("AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL", "true")
    monkeypatch.setenv("AGENT_MINI_IMAGE_CAPTION_MAX_CHARS", "120")
    overridden = Settings.load(path="missing-settings.yaml")

    assert overridden.image_captions_include_in_retrieval is True
    assert overridden.image_caption_max_chars == 120


def test_rejects_non_positive_image_caption_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MINI_IMAGE_CAPTION_MAX_CHARS", "0")

    with pytest.raises(ValueError, match="positive"):
        Settings.load(path="missing-settings.yaml")


def test_build_index_text_is_default_off_and_deterministic() -> None:
    caption = ImageCaption("img-1", 2, "p2", "第二页流程图", "manual", None)
    chunk = Chunk(
        id="chunk-1",
        document_id="doc-1",
        chunk_index=0,
        text="原始正文",
        metadata={"page": 2, "image_captions": [caption.to_dict()]},
    )

    assert build_index_text(chunk, enabled=False, max_chars=20) == "原始正文"
    assert build_index_text(chunk, enabled=True, max_chars=20) == (
        "原始正文\n\n[Image caption] 第二页流程图"
    )
    duplicate = replace(
        chunk,
        metadata={"page": 2, "image_captions": [caption.to_dict(), caption.to_dict()]},
    )
    assert build_index_text(duplicate, enabled=True, max_chars=3).count("[Image caption]") == 1
