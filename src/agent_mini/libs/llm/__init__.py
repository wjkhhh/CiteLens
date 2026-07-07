# 功能：导出 LLM provider 抽象接口和 OpenAI-compatible 实现。
"""LLM provider contracts."""

from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM

__all__ = ["BaseLLM", "OpenAICompatibleLLM"]
