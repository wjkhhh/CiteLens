# 功能：通过 OpenAI-compatible Chat Completions API 为单张内存图片生成安全 Caption。
"""OpenAI-compatible vision caption provider."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

from agent_mini.external_config import validate_external_url
from agent_mini.libs.http import JsonHttpClient
from agent_mini.libs.vision.base import BaseVisionCaptioner

_SUPPORTED_MIME_TYPES = frozenset({"image/png", "image/jpeg", "image/jpg"})
_CAPTION_PROMPT = (
    "请用简洁、客观的中文描述图片内容，并保留图表标题、坐标、图例和"
    "清晰可见的关键文字。只返回说明正文。"
)


@dataclass(frozen=True)
class VisionCaptionResult:
    """Caption text plus optional provider-reported token usage."""

    caption: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None


class OpenAICompatibleVisionCaptioner(BaseVisionCaptioner):
    """Caption provider for OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout: int = 60,
        max_caption_chars: int = 500,
        caption_prompt: str | None = None,
        http: Any | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Vision api_key is required.")
        if not base_url:
            raise ValueError("Vision base_url is required.")
        if not model:
            raise ValueError("Vision model is required.")
        if timeout <= 0:
            raise ValueError("Vision timeout must be positive.")
        if max_caption_chars <= 0:
            raise ValueError("Vision max_caption_chars must be positive.")
        self.api_key = api_key
        self.base_url = validate_external_url(base_url, field_name="Vision base_url").rstrip("/")
        self.model = model
        self.provider_name = f"openai-compatible:{model}"
        self.timeout = timeout
        self.max_caption_chars = max_caption_chars
        self.caption_prompt = _CAPTION_PROMPT if caption_prompt is None else caption_prompt
        self.http = http or JsonHttpClient()

    def caption_image(self, content: bytes, mime_type: str) -> str:
        """Request a caption for a supported, non-empty in-memory image."""
        return self.caption_image_with_usage(content, mime_type).caption

    def caption_image_with_usage(self, content: bytes, mime_type: str) -> VisionCaptionResult:
        """Request one caption and retain safe token counters when supplied."""
        if not isinstance(content, bytes) or not content:
            raise ValueError("Image content must be non-empty bytes.")
        if mime_type not in _SUPPORTED_MIME_TYPES:
            raise ValueError("Image MIME type is not supported.")

        data_url = f"data:{mime_type};base64,{base64.b64encode(content).decode('ascii')}"
        response = self.http.request_json(
            "POST",
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": self.caption_prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
                "stream": False,
            },
            timeout=self.timeout,
        )
        usage = response.get("usage") if isinstance(response, dict) else None
        return VisionCaptionResult(
            caption=self._caption_from_response(response),
            prompt_tokens=_usage_value(usage, "prompt_tokens"),
            completion_tokens=_usage_value(usage, "completion_tokens"),
            total_tokens=_usage_value(usage, "total_tokens"),
        )

    def _caption_from_response(self, response: object) -> str:
        if not isinstance(response, dict):
            raise ValueError("Caption response must include non-empty text content.")
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("Caption response must include non-empty text content.")
        first = choices[0]
        if not isinstance(first, dict):
            raise ValueError("Caption response must include non-empty text content.")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ValueError("Caption response must include non-empty text content.")
        content = message.get("content")
        if not isinstance(content, str):
            raise ValueError("Caption response must include non-empty text content.")
        caption = content.strip()
        if not caption:
            raise ValueError("Caption response must include non-empty text content.")
        return caption[: self.max_caption_chars]


def _usage_value(usage: object, name: str) -> int | None:
    if not isinstance(usage, dict):
        return None
    value = usage.get(name)
    return value if isinstance(value, int) and value >= 0 else None
