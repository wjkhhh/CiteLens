# 功能：导出 Embedding provider 抽象接口、默认 hash embedding 和 OpenAI-compatible 实现。
"""Embedding provider contracts and defaults."""

from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding

__all__ = ["BaseEmbedding", "HashEmbedding", "OpenAICompatibleEmbedding"]
