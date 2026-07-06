# 功能：导出 Embedding provider 抽象接口和阶段 C 默认 hash embedding 实现。
"""Embedding provider contracts and defaults."""

from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.embedding.hash import HashEmbedding

__all__ = ["BaseEmbedding", "HashEmbedding"]
