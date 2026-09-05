# 功能：提供本地 BM25 稀疏索引的构建、语言感知分词、持久化迁移和关键词检索能力。
from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agent_mini.core.types import ChunkRecord, RetrievalResult

_TOKEN_PATTERN = re.compile(
    r"[A-Za-z][A-Za-z0-9_]*|\d+(?:\.\d+)?|[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+"
)
_CJK_TOKEN_PATTERN = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+$")
_ENGLISH_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "what",
        "which",
        "with",
    }
)


class BM25Indexer:
    """Small JSON-backed BM25 indexer with deterministic CJK bigram fallback."""

    tokenizer_version = "cjk-bigram-stopwords-v2"

    def __init__(self, persist_dir: str | Path = "data/db/bm25") -> None:
        self.persist_dir = Path(persist_dir)
        self.index_path = self.persist_dir / "index.json"
        self._documents, needs_migration = self._load()
        if needs_migration:
            self._persist()

    def upsert(self, records: list[ChunkRecord]) -> int:
        for record in records:
            index_text = record.index_text or record.text
            terms = Counter(_tokenize(index_text))
            self._documents[record.chunk_id] = {
                "text": record.text,
                "index_text": record.index_text,
                "metadata": dict(record.metadata),
                "terms": dict(terms),
                "length": sum(terms.values()),
            }
        self._persist()
        return len(records)

    def query(
        self,
        text: str,
        *,
        top_k: int,
        filters: Mapping[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        if top_k <= 0 or not self._documents:
            return []

        query_terms = _tokenize(text)
        documents = {
            chunk_id: document
            for chunk_id, document in self._documents.items()
            if _metadata_matches(document.get("metadata", {}), filters)
        }
        avg_len = self._average_document_length(documents)
        scored: list[RetrievalResult] = []
        for chunk_id, document in documents.items():
            score = self._score(query_terms, document, avg_len, documents)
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
                    index_text=document.get("index_text"),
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

    def _score(
        self,
        query_terms: list[str],
        document: dict[str, Any],
        avg_len: float,
        documents: Mapping[str, dict[str, Any]] | None = None,
    ) -> float:
        k1 = 1.5
        b = 0.75
        terms = document.get("terms", {})
        doc_len = max(float(document.get("length", 0)), 1.0)
        score = 0.0
        for term in query_terms:
            frequency = float(terms.get(term, 0))
            if frequency == 0:
                continue
            score += self._idf(term, documents) * (
                frequency * (k1 + 1) / (frequency + k1 * (1 - b + b * doc_len / max(avg_len, 1.0)))
            )
        return score

    def _idf(
        self,
        term: str,
        documents: Mapping[str, dict[str, Any]] | None = None,
    ) -> float:
        corpus = documents if documents is not None else self._documents
        total = len(corpus)
        containing = sum(1 for document in corpus.values() if term in document.get("terms", {}))
        return math.log(1 + (total - containing + 0.5) / (containing + 0.5))

    def _average_document_length(
        self,
        documents: Mapping[str, dict[str, Any]] | None = None,
    ) -> float:
        corpus = documents if documents is not None else self._documents
        if not corpus:
            return 0.0
        return sum(float(document.get("length", 0)) for document in corpus.values()) / len(corpus)

    def _load(self) -> tuple[dict[str, dict[str, Any]], bool]:
        if not self.index_path.exists():
            return {}, False
        raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        documents = dict(raw.get("documents", {}))
        needs_migration = raw.get("tokenizer_version") != self.tokenizer_version
        if needs_migration:
            for document in documents.values():
                terms = Counter(
                    _tokenize(str(document.get("index_text") or document.get("text", "")))
                )
                document["terms"] = dict(terms)
                document["length"] = sum(terms.values())
        return documents, needs_migration

    def _persist(self) -> None:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "tokenizer_version": self.tokenizer_version,
            "documents": dict(sorted(self._documents.items())),
        }
        self.index_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _tokenize(text: str) -> list[str]:
    terms: list[str] = []
    for match in _TOKEN_PATTERN.finditer(text):
        token = match.group(0).lower()
        if _CJK_TOKEN_PATTERN.fullmatch(token):
            terms.extend(_cjk_bigrams(token))
        elif token not in _ENGLISH_STOPWORDS:
            terms.append(token)
    return terms


def _cjk_bigrams(token: str) -> list[str]:
    if len(token) == 1:
        return [token]
    return [token[index : index + 2] for index in range(len(token) - 1)]


def _metadata_matches(metadata: object, filters: Mapping[str, Any] | None) -> bool:
    if not filters:
        return True
    if not isinstance(metadata, dict):
        return False
    return all(metadata.get(key) == value for key, value in filters.items())
