# 功能：导出向量存储组件抽象、本地 Chroma 占位实现和 Qdrant 真实服务实现。
"""Vector store contracts and defaults."""

from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore

__all__ = ["BaseVectorStore", "ChromaStore", "QdrantVectorStore"]
