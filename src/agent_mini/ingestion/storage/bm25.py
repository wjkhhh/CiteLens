# 功能：提供本地 BM25 稀疏索引的构建、持久化和关键词检索能力。
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from agent_mini.core.types import ChunkRecord, RetrievalResult

_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)


class BM25Indexer:
    """Small JSON-backed BM25 indexer for MVP hybrid retrieval."""

    def __init__(self, persist_dir: str | Path = "data/db/bm25") -> None:
        self.persist_dir = Path(persist_dir)
        self.index_path = self.persist_dir / "index.json"
        self._documents: dict[str, dict[str, Any]] = self._load()

    def upsert(self, records: list[ChunkRecord]) -> int:
        for record in records:
            terms = Counter(_tokenize(record.text))
            self._documents[record.chunk_id] = {
                "text": record.text,
                "metadata": dict(record.metadata),
                "terms": dict(terms),
                "length": sum(terms.values()),
            }
        self._persist()
        return len(records)

    def query(self, text: str, *, top_k: int) -> list[RetrievalResult]:
        if top_k <= 0 or not self._documents:
            return []

        query_terms = _tokenize(text)
        avg_len = self._average_document_length()
        scored: list[RetrievalResult] = []
        for chunk_id, document in self._documents.items():
            score = self._score(query_terms, document, avg_len)
            if score <= 0:
                continue
            scored.append(
                RetrievalResult(
                    chunk_id=chunk_id,
                    text=str(document["text"]),
                    metadata=dict(document.get("metadata", {})),
                    sparse_score=score,
                )
            )

        scored.sort(key=lambda result: result.sparse_score or 0.0, reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        return len(self._documents)

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        records: list[ChunkRecord] = []
        for chunk_id in ids:
            document = self._documents.get(chunk_id)
            if document is None:
                continue
            records.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    text=str(document["text"]),
                    metadata=dict(document.get("metadata", {})),
                    sparse_terms=dict(document.get("terms", {})),
                )
            )
        return records

    def delete_by_ids(self, ids: list[str]) -> int:
        deleted = 0
        for chunk_id in ids:
            if chunk_id in self._documents:
                del self._documents[chunk_id]
                deleted += 1
        if deleted:
            self._persist()
        return deleted

    def _score(self, query_terms: list[str], document: dict[str, Any], avg_len: float) -> float:
        k1 = 1.5
        b = 0.75
        terms = document.get("terms", {})
        doc_len = max(float(document.get("length", 0)), 1.0)
        score = 0.0
        for term in query_terms:
            frequency = float(terms.get(term, 0))
            if frequency == 0:
                continue
            score += self._idf(term) * (
                frequency * (k1 + 1) / (frequency + k1 * (1 - b + b * doc_len / max(avg_len, 1.0)))
            )
        return score

    def _idf(self, term: str) -> float:
        total = len(self._documents)
        containing = sum(
            1 for document in self._documents.values() if term in document.get("terms", {})
        )
        return math.log(1 + (total - containing + 0.5) / (containing + 0.5))

    def _average_document_length(self) -> float:
        if not self._documents:
            return 0.0
        return sum(float(document.get("length", 0)) for document in self._documents.values()) / len(
            self._documents
        )

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.index_path.exists():
            return {}
        raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        return dict(raw.get("documents", {}))

    def _persist(self) -> None:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        payload = {"documents": dict(sorted(self._documents.items()))}
        self.index_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _tokenize(text: str) -> list[str]:
    return [match.group(0).lower() for match in _TOKEN_PATTERN.finditer(text)]
