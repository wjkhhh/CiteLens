# 功能：验证图片说明规范化、页码关联、配置和检索文本增强边界。
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import Chunk, ChunkRecord, ImageCaption
from agent_mini.ingestion.encoding import DenseEncoder
from agent_mini.ingestion.image_captions import (
    build_index_text,
    captions_for_chunk,
    normalize_image_captions,
)
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore


class RecordingEmbedding(BaseEmbedding):
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.model_name = "recording"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [[1.0, 0.0] for _ in texts]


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


def test_dense_encoder_separates_original_text_from_caption_index_text() -> None:
    embedding = RecordingEmbedding()
    caption = ImageCaption("img-1", 2, "p2", "第二页流程图")
    chunk = Chunk(
        id="chunk-1",
        document_id="doc-1",
        chunk_index=0,
        text="原始正文",
        metadata={"page": 2, "image_captions": [caption.to_dict()]},
    )

    record = DenseEncoder(embedding, include_image_captions=True, max_caption_chars=20).encode(
        [chunk]
    )[0]

    assert record.text == "原始正文"
    assert record.index_text == "原始正文\n\n[Image caption] 第二页流程图"
    assert embedding.texts == [record.index_text]


def test_dense_encoder_default_keeps_legacy_index_behavior() -> None:
    embedding = RecordingEmbedding()
    chunk = Chunk(
        id="chunk-1",
        document_id="doc-1",
        chunk_index=0,
        text="原始正文",
        metadata={
            "page": 2,
            "image_captions": [ImageCaption("img-1", 2, "p2", "流程图").to_dict()],
        },
    )

    record = DenseEncoder(embedding).encode([chunk])[0]

    assert record.index_text is None
    assert embedding.texts == ["原始正文"]


def test_chroma_round_trips_index_text_and_loads_legacy_records(tmp_path) -> None:
    store = ChromaStore(tmp_path / "new")
    record = ChunkRecord(
        chunk_id="chunk-new",
        text="正文",
        index_text="正文\n\n[Image caption] 图示",
        embedding=[1.0, 0.0],
    )
    store.upsert([record])

    assert ChromaStore(tmp_path / "new").get_by_ids(["chunk-new"])[0] == record

    legacy_path = tmp_path / "legacy" / "records.json"
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_text(
        json.dumps(
            {
                "records": {
                    "chunk-old": {
                        "text": "旧正文",
                        "metadata": {},
                        "embedding": [1.0, 0.0],
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    legacy = ChromaStore(legacy_path.parent).get_by_ids(["chunk-old"])[0]
    assert legacy.text == "旧正文"
    assert legacy.index_text is None
