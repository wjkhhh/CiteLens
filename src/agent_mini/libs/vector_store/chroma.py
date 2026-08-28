# 功能：提供阶段 C 默认向量存储实现，使用 JSON 文件持久化 ChunkRecord 并支持余弦检索。
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from agent_mini.core.types import ChunkRecord, RetrievalResult
from agent_mini.libs.vector_store.base import BaseVectorStore


class ChromaStore(BaseVectorStore):
    """Local JSON-backed vector store with the ChromaStore interface."""

    def __init__(self, persist_dir: str | Path = "data/db/chroma") -> None:
        self.persist_dir = Path(persist_dir)
        self.records_path = self.persist_dir / "records.json"
        self._records: dict[str, ChunkRecord] = self._load()

    def upsert(self, records: list[ChunkRecord]) -> int:
        for record in records:
            self._records[record.chunk_id] = record
        self._persist()
        return len(records)

    def query(
        self,
        vector: list[float],
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        if top_k <= 0:
            return []

        scored: list[RetrievalResult] = []
        for record in self._records.values():
            if filters and not _metadata_matches(record.metadata, filters):
                continue
            score = _cosine_similarity(vector, record.embedding or [])
            scored.append(
                RetrievalResult(
                    chunk_id=record.chunk_id,
                    text=record.text,
                    metadata=dict(record.metadata),
                    dense_score=score,
                )
            )

        scored.sort(key=lambda result: result.dense_score or 0.0, reverse=True)
        return scored[:top_k]

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        return [self._records[record_id] for record_id in ids if record_id in self._records]

    def delete_by_ids(self, ids: list[str]) -> int:
        deleted_ids = [record_id for record_id in dict.fromkeys(ids) if record_id in self._records]
        for record_id in deleted_ids:
            del self._records[record_id]
        if deleted_ids:
            self._persist()
        return len(deleted_ids)

    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        deleted_ids = [
            record_id
            for record_id, record in self._records.items()
            if _metadata_matches(record.metadata, filters)
        ]
        for record_id in deleted_ids:
            del self._records[record_id]
        if deleted_ids:
            self._persist()
        return len(deleted_ids)

    def _load(self) -> dict[str, ChunkRecord]:
        if not self.records_path.exists():
            return {}
        raw = json.loads(self.records_path.read_text(encoding="utf-8"))
        return {
            chunk_id: ChunkRecord(
                chunk_id=chunk_id,
                text=payload["text"],
                index_text=payload.get("index_text"),
                metadata=payload.get("metadata", {}),
                embedding=payload.get("embedding"),
                embedding_model=payload.get("embedding_model"),
                embedding_dim=payload.get("embedding_dim"),
                sparse_terms=payload.get("sparse_terms", {}),
            )
            for chunk_id, payload in raw.get("records", {}).items()
        }

    def _persist(self) -> None:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "records": {
                chunk_id: record.to_dict() for chunk_id, record in sorted(self._records.items())
            }
        }
        self.records_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _metadata_matches(metadata: dict[str, Any], filters: dict[str, Any]) -> bool:
    return all(metadata.get(key) == value for key, value in filters.items())


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)
