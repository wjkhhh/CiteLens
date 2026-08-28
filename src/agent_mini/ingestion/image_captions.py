# 功能：规范化图片说明元数据，并构造与原文分离的检索增强文本。
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from agent_mini.core.types import Chunk, ImageCaption


def normalize_image_captions(value: object) -> tuple[ImageCaption, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError("image_captions must be a sequence.")

    captions: list[ImageCaption] = []
    for index, item in enumerate(value):
        if isinstance(item, ImageCaption):
            captions.append(item)
            continue
        if not isinstance(item, Mapping):
            raise ValueError(f"image_captions[{index}] must be an object.")
        captions.append(_caption_from_mapping(item, index=index))
    return tuple(captions)


def captions_for_chunk(metadata: Mapping[str, Any]) -> tuple[ImageCaption, ...]:
    captions = normalize_image_captions(metadata.get("image_captions"))
    page = metadata.get("page")
    return tuple(
        caption
        for caption in captions
        if caption.page is None or (page is not None and str(caption.page) == str(page))
    )


def build_index_text(chunk: Chunk, *, enabled: bool, max_chars: int) -> str:
    if not enabled:
        return chunk.text
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")

    caption_lines: list[str] = []
    seen: set[tuple[str, str]] = set()
    for item in captions_for_chunk(chunk.metadata):
        key = (item.image_id, item.caption)
        if key in seen:
            continue
        seen.add(key)
        caption_lines.append(f"[Image caption] {item.caption[:max_chars]}")
    if not caption_lines:
        return chunk.text
    return f"{chunk.text}\n\n" + "\n".join(caption_lines)


def _caption_from_mapping(value: Mapping[str, object], *, index: int) -> ImageCaption:
    image_id = _required_text(value, "image_id", index=index)
    source_ref = _required_text(value, "source_ref", index=index)
    caption = _required_text(value, "caption", index=index)
    provider = _optional_text(value.get("provider"))
    confidence = _confidence(value.get("confidence"), index=index)
    page = _page(value.get("page"))
    return ImageCaption(
        image_id=image_id,
        page=page,
        source_ref=source_ref,
        caption=caption,
        provider=provider,
        confidence=confidence,
    )


def _required_text(value: Mapping[str, object], key: str, *, index: int) -> str:
    text = _optional_text(value.get(key))
    if text is None:
        raise ValueError(f"image_captions[{index}].{key} is required.")
    return text


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _confidence(value: object, *, index: int) -> float | None:
    if value is None:
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"image_captions[{index}].confidence must be numeric.") from exc
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"image_captions[{index}].confidence must be between 0 and 1.")
    return confidence


def _page(value: object) -> int | str | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    return text or None
