# 功能：接入 OpenAI-compatible Chat Completions API，支持 DeepSeek 等真实 LLM 服务。
from __future__ import annotations

from typing import Any

from agent_mini.external_config import validate_external_url
from agent_mini.libs.http import JsonHttpClient
from agent_mini.libs.llm.base import BaseLLM


class OpenAICompatibleLLM(BaseLLM):
    """LLM provider for OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout: int = 60,
        http: Any | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("LLM api_key is required.")
        if not base_url:
            raise ValueError("LLM base_url is required.")
        if not model:
            raise ValueError("LLM model is required.")
        self.api_key = api_key
        self.base_url = validate_external_url(base_url, field_name="LLM base_url").rstrip("/")
        self.model = model
        self.model_name = f"openai-compatible:{model}"
        self.timeout = timeout
        self.http = http or JsonHttpClient()

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        response = self.http.request_json(
            "POST",
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={"model": self.model, "messages": messages},
            timeout=self.timeout,
        )
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("LLM response must include at least one choice.")
        first = choices[0]
        if not isinstance(first, dict):
            raise ValueError("LLM choice must be an object.")
        message = first.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
        text = first.get("text")
        if isinstance(text, str):
            return text
        raise ValueError("LLM response choice is missing text content.")
