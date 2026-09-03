# 功能：验证 OpenAI-compatible 视觉 Caption 请求、响应和安全边界。
from __future__ import annotations

import base64

import pytest

from agent_mini.libs.vision.openai_compatible import OpenAICompatibleVisionCaptioner


class FakeHttp:
    def __init__(self, response: object) -> None:
        self.response = response
        self.request: dict[str, object] | None = None

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        payload: dict[str, object] | None = None,
        timeout: int = 30,
    ) -> object:
        self.request = {
            "method": method,
            "url": url,
            "headers": headers,
            "payload": payload,
            "timeout": timeout,
        }
        return self.response


def _captioner(response: object, **overrides: object) -> OpenAICompatibleVisionCaptioner:
    arguments: dict[str, object] = {
        "api_key": "vision-secret",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "vision-endpoint",
        "timeout": 60,
        "max_caption_chars": 500,
        "http": FakeHttp(response),
    }
    arguments.update(overrides)
    return OpenAICompatibleVisionCaptioner(**arguments)


def test_vision_captioner_sends_data_url_and_returns_text() -> None:
    http = FakeHttp({"choices": [{"message": {"content": "流程图展示检索步骤"}}]})
    captioner = OpenAICompatibleVisionCaptioner(
        api_key="vision-secret",
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        model="vision-endpoint",
        timeout=60,
        max_caption_chars=500,
        http=http,
    )

    caption = captioner.caption_image(b"png-bytes", "image/png")

    assert caption == "流程图展示检索步骤"
    assert captioner.provider_name == "openai-compatible:vision-endpoint"
    assert http.request is not None
    assert http.request["method"] == "POST"
    assert str(http.request["url"]).endswith("/chat/completions")
    assert http.request["headers"] == {"Authorization": "Bearer vision-secret"}
    assert http.request["timeout"] == 60
    assert http.request["payload"] == {
        "model": "vision-endpoint",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "请用简洁、客观的中文描述图片内容，并保留图表标题、坐标、图例和"
                            "清晰可见的关键文字。只返回说明正文。"
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/png;base64,"
                            + base64.b64encode(b"png-bytes").decode("ascii")
                        },
                    },
                ],
            }
        ],
        "stream": False,
    }


def test_vision_captioner_uses_explicit_caption_prompt() -> None:
    http = FakeHttp({"choices": [{"message": {"content": "图表说明"}}]})
    captioner = OpenAICompatibleVisionCaptioner(
        api_key="vision-secret",
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        model="vision-endpoint",
        caption_prompt="识别图表类型和所有可见标签。",
        http=http,
    )

    captioner.caption_image(b"png-bytes", "image/png")

    assert http.request is not None
    payload = http.request["payload"]
    assert payload["messages"][0]["content"][0] == {
        "type": "text",
        "text": "识别图表类型和所有可见标签。",
    }


def test_vision_captioner_returns_caption_with_optional_usage_metadata() -> None:
    captioner = _captioner(
        {
            "choices": [{"message": {"content": "柱状图包含五根彩色柱子"}}],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 18,
                "total_tokens": 138,
            },
        }
    )

    result = captioner.caption_image_with_usage(b"png-bytes", "image/png")

    assert result.caption == "柱状图包含五根彩色柱子"
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 18
    assert result.total_tokens == 138


@pytest.mark.parametrize("content", [b"", bytearray()])
def test_vision_captioner_rejects_empty_image_content(content: bytes | bytearray) -> None:
    captioner = _captioner({"choices": [{"message": {"content": "unused"}}]})

    with pytest.raises(ValueError, match="content"):
        captioner.caption_image(content, "image/png")


@pytest.mark.parametrize("mime_type", ["image/gif", "image/webp", "image/png; charset=binary", ""])
def test_vision_captioner_rejects_unsupported_mime_type(mime_type: str) -> None:
    captioner = _captioner({"choices": [{"message": {"content": "unused"}}]})

    with pytest.raises(ValueError, match="MIME"):
        captioner.caption_image(b"image", mime_type)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"choices": []},
        {"choices": [None]},
        {"choices": [{}]},
        {"choices": [{"message": None}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": ["not-text"]}}]},
        {"choices": [{"message": {"content": "   "}}]},
    ],
)
def test_vision_captioner_rejects_invalid_or_empty_response(response: object) -> None:
    captioner = _captioner(response)

    with pytest.raises(ValueError, match="Caption response"):
        captioner.caption_image(b"image", "image/jpeg")


def test_vision_captioner_strips_and_truncates_caption() -> None:
    captioner = _captioner(
        {"choices": [{"message": {"content": "  超出上限的图片说明  "}}]},
        max_caption_chars=5,
    )

    caption = captioner.caption_image(b"image", "image/jpg")

    assert caption == "超出上限的"


@pytest.mark.parametrize(
    ("argument", "value"),
    [
        ("api_key", ""),
        ("base_url", ""),
        ("model", ""),
        ("timeout", 0),
        ("max_caption_chars", 0),
    ],
)
def test_vision_captioner_rejects_invalid_constructor_arguments(
    argument: str, value: object
) -> None:
    kwargs: dict[str, object] = {argument: value}

    with pytest.raises(ValueError):
        _captioner({"choices": []}, **kwargs)
