# 功能：导出向量存储组件抽象和 Chroma 占位实现。
"""Vector store contracts and defaults."""

from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.libs.vector_store.chroma import ChromaStore

__all__ = ["BaseVectorStore", "ChromaStore"]
