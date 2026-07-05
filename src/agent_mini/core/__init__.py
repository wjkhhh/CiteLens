# 功能：集中导出核心数据契约，供摄取、检索、MCP 和追踪链路复用。
"""Core contracts and data types."""

from agent_mini.core.types import (
    Chunk,
    ChunkRecord,
    Citation,
    Document,
    IndexManifest,
    RetrievalResult,
    TraceContext,
    TraceStage,
)

__all__ = [
    "Chunk",
    "ChunkRecord",
    "Citation",
    "Document",
    "IndexManifest",
    "RetrievalResult",
    "TraceContext",
    "TraceStage",
]
