# 功能：定义文本生成 LLM 组件的抽象接口。
"""LLM abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseLLM(ABC):
    """Generates text from a prompt."""

    @abstractmethod
    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Return generated text for a prompt."""
