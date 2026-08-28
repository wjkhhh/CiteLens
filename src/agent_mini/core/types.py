# 功能：定义文档、切块、检索结果、引用、追踪和索引清单等共享数据类型。
"""Shared data contracts for ingestion, retrieval, MCP responses, and tracing."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

Metadata = dict[str, Any]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class ImageCaption:
    image_id: str
    page: int | str | None
    source_ref: str
    caption: str
    provider: str | None = None
    confidence: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Document:
    id: str
    source: str
    text: str
    metadata: Metadata = field(default_factory=dict)
    collection: str = "default"
    content_hash: str | None = None
    parser_version: str | None = None
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    chunk_index: int
    text: str
    metadata: Metadata = field(default_factory=dict)
    start_offset: int | None = None
    end_offset: int | None = None
    chunker_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ChunkRecord:
    chunk_id: str
    text: str
    index_text: str | None = None
    metadata: Metadata = field(default_factory=dict)
    embedding: list[float] | None = None
    embedding_model: str | None = None
    embedding_dim: int | None = None
    sparse_terms: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RetrievalResult:
    chunk_id: str
    text: str
    metadata: Metadata = field(default_factory=dict)
    dense_score: float | None = None
    sparse_score: float | None = None
    fusion_score: float | None = None
    rerank_score: float | None = None

    @property
    def best_score(self) -> float | None:
        if self.rerank_score is not None:
            return self.rerank_score
        if self.fusion_score is not None:
            return self.fusion_score
        if self.dense_score is not None:
            return self.dense_score
        return self.sparse_score

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["best_score"] = self.best_score
        return payload


@dataclass(frozen=True)
class Citation:
    source: str
    chunk_id: str
    page: int | str | None = None
    score: float | None = None
    snippet: str | None = None
    image_captions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if not self.image_captions:
            payload.pop("image_captions")
        return payload


@dataclass(frozen=True)
class TraceStage:
    stage: str
    method: str
    elapsed_ms: float
    details: Metadata = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TraceContext:
    trace_id: str
    trace_type: str
    started_at: str
    finished_at: str | None = None
    stages: list[TraceStage] = field(default_factory=list)

    @classmethod
    def start(cls, trace_type: str, trace_id: str | None = None) -> TraceContext:
        return cls(trace_id=trace_id or str(uuid4()), trace_type=trace_type, started_at=_now_iso())

    def record_stage(
        self,
        stage: str,
        *,
        method: str,
        elapsed_ms: float,
        details: Metadata | None = None,
        error: str | None = None,
    ) -> None:
        self.stages.append(
            TraceStage(
                stage=stage,
                method=method,
                elapsed_ms=elapsed_ms,
                details=details or {},
                error=error,
            )
        )

    def finish(self) -> None:
        self.finished_at = _now_iso()

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "trace_type": self.trace_type,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "stages": [stage.to_dict() for stage in self.stages],
        }


@dataclass(frozen=True)
class IndexManifest:
    document_id: str
    collection: str
    source_path: str
    content_hash: str
    chunk_ids: list[str] = field(default_factory=list)
    vector_store_ids: list[str] = field(default_factory=list)
    bm25_doc_ids: list[str] = field(default_factory=list)
    image_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
