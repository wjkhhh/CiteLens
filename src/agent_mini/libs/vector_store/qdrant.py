# 功能：接入 Qdrant REST API，提供真实向量存储 provider。
from __future__ import annotations

from typing import Any
from uuid import NAMESPACE_URL, uuid5

from agent_mini.core.types import ChunkRecord, RetrievalResult
from agent_mini.external_config import validate_external_url
from agent_mini.libs.http import JsonHttpClient, JsonHttpError
from agent_mini.libs.vector_store.base import BaseVectorStore


class QdrantVectorStore(BaseVectorStore):
    """Qdrant REST implementation of BaseVectorStore."""

    def __init__(
        self,
        *,
        url: str,
        collection: str,
        vector_size: int,
        distance: str = "cosine",
        api_key: str | None = None,
        timeout: int = 30,
        http: Any | None = None,
    ) -> None:
        if not url:
            raise ValueError("Qdrant url is required.")
        if not collection:
            raise ValueError("Qdrant collection is required.")
        if vector_size <= 0:
            raise ValueError("Qdrant vector_size must be positive.")
        self.url = validate_external_url(url, field_name="Qdrant url").rstrip("/")
        self.collection = collection
        self.vector_size = vector_size
        self.distance = _normalize_distance(distance)
        self.api_key = api_key or ""
        self.timeout = timeout
        self.http = http or JsonHttpClient()
        self._collection_ready = False

    def ensure_collection(self) -> None:
        if self._collection_ready:
            return
        try:
            self.http.request_json(
                "GET",
                self._collection_url(),
                headers=self._headers(),
                timeout=self.timeout,
            )
        except JsonHttpError as exc:
            if exc.status_code != 404:
                raise
            self.http.request_json(
                "PUT",
                self._collection_url(),
                headers=self._headers(),
                payload={"vectors": {"size": self.vector_size, "distance": self.distance}},
                timeout=self.timeout,
            )
        self._collection_ready = True

    def upsert(self, records: list[ChunkRecord]) -> int:
        if not records:
            return 0
        points = []
        for record in records:
            if not record.embedding:
                continue
            points.append(
                {
                    "id": _qdrant_point_id(record.chunk_id),
                    "vector": record.embedding,
                    "payload": _payload_from_record(record),
                }
            )
        if not points:
            return 0
        self.ensure_collection()
        self.http.request_json(
            "PUT",
            self._points_url("?wait=true"),
            headers=self._headers(),
            payload={"points": points},
            timeout=self.timeout,
        )
        return len(points)

    def query(
        self,
        vector: list[float],
        *,
        top_k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievalResult]:
        if top_k <= 0:
            return []
        payload: dict[str, Any] = {"vector": vector, "limit": top_k, "with_payload": True}
        qdrant_filter = _qdrant_filter(filters)
        if qdrant_filter:
            payload["filter"] = qdrant_filter
        response = self.http.request_json(
            "POST",
            self._points_url("/search"),
            headers=self._headers(),
            payload=payload,
            timeout=self.timeout,
        )
        raw_results = response.get("result", [])
        if not isinstance(raw_results, list):
            raise ValueError("Qdrant search response result must be a list.")
        return [_retrieval_result_from_point(point) for point in raw_results]

    def get_by_ids(self, ids: list[str]) -> list[ChunkRecord]:
        if not ids:
            return []
        response = self.http.request_json(
            "POST",
            self._points_url(),
            headers=self._headers(),
            payload={
                "ids": [_qdrant_point_id(item) for item in ids],
                "with_payload": True,
                "with_vector": True,
            },
            timeout=self.timeout,
        )
        raw_results = response.get("result", [])
        if not isinstance(raw_results, list):
            raise ValueError("Qdrant get response result must be a list.")
        return [_record_from_point(point) for point in raw_results]

    def delete_by_ids(self, ids: list[str]) -> int:
        if not ids:
            return 0
        requested_point_ids = [_qdrant_point_id(item) for item in ids]
        try:
            response = self.http.request_json(
                "POST",
                self._points_url("/scroll"),
                headers=self._headers(),
                payload={
                    "filter": {"must": [{"has_id": requested_point_ids}]},
                    "limit": len(requested_point_ids),
                    "with_payload": True,
                    "with_vector": False,
                },
                timeout=self.timeout,
            )
        except JsonHttpError as exc:
            if exc.status_code == 404:
                return 0
            raise
        result = response.get("result", {})
        if not isinstance(result, dict):
            raise ValueError("Qdrant scroll response result must be an object.")
        raw_points = result.get("points", [])
        if not isinstance(raw_points, list):
            raise ValueError("Qdrant scroll response points must be a list.")
        actual_point_ids = [
            point["id"]
            for point in raw_points
            if isinstance(point, dict) and point.get("id") is not None
        ]
        if not actual_point_ids:
            return 0
        self.http.request_json(
            "POST",
            self._points_url("/delete?wait=true"),
            headers=self._headers(),
            payload={"points": actual_point_ids},
            timeout=self.timeout,
        )
        return len(actual_point_ids)

    def delete_by_metadata(self, filters: dict[str, Any]) -> int:
        qdrant_filter = _qdrant_filter(filters)
        if not qdrant_filter:
            return 0
        count_response = self.http.request_json(
            "POST",
            self._points_url("/count"),
            headers=self._headers(),
            payload={"filter": qdrant_filter, "exact": True},
            timeout=self.timeout,
        )
        count_payload = count_response.get("result", {})
        deleted_count = int(count_payload.get("count", 0)) if isinstance(count_payload, dict) else 0
        self.http.request_json(
            "POST",
            self._points_url("/delete?wait=true"),
            headers=self._headers(),
            payload={"filter": qdrant_filter},
            timeout=self.timeout,
        )
        return deleted_count

    def _headers(self) -> dict[str, str]:
        return {"api-key": self.api_key} if self.api_key else {}

    def _collection_url(self) -> str:
        return f"{self.url}/collections/{self.collection}"

    def _points_url(self, suffix: str = "") -> str:
        return f"{self._collection_url()}/points{suffix}"


def _qdrant_point_id(chunk_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"agent-mini:{chunk_id}"))


def _normalize_distance(distance: str) -> str:
    normalized = distance.strip().lower()
    if normalized == "cosine":
        return "Cosine"
    if normalized == "dot":
        return "Dot"
    if normalized in {"euclid", "euclidean"}:
        return "Euclid"
    raise ValueError(f"Unsupported Qdrant distance: {distance}")


def _payload_from_record(record: ChunkRecord) -> dict[str, Any]:
    return {
        "chunk_id": record.chunk_id,
        "text": record.text,
        "index_text": record.index_text,
        "metadata": dict(record.metadata),
        "embedding_model": record.embedding_model,
        "embedding_dim": record.embedding_dim,
        "sparse_terms": dict(record.sparse_terms),
    }


def _qdrant_filter(filters: dict[str, Any] | None) -> dict[str, Any] | None:
    if not filters:
        return None
    return {
        "must": [
            {"key": f"metadata.{key}", "match": {"value": value}}
            for key, value in sorted(filters.items())
        ]
    }


def _retrieval_result_from_point(point: dict[str, Any]) -> RetrievalResult:
    payload = point.get("payload", {}) if isinstance(point, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    metadata = payload.get("metadata", {})
    return RetrievalResult(
        chunk_id=str(payload.get("chunk_id", point.get("id"))),
        text=str(payload.get("text", "")),
        metadata=dict(metadata) if isinstance(metadata, dict) else {},
        dense_score=float(point.get("score", 0.0)),
    )


def _record_from_point(point: dict[str, Any]) -> ChunkRecord:
    payload = point.get("payload", {}) if isinstance(point, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    sparse_terms = payload.get("sparse_terms", {})
    metadata = payload.get("metadata", {})
    return ChunkRecord(
        chunk_id=str(payload.get("chunk_id", point.get("id"))),
        text=str(payload.get("text", "")),
        index_text=payload.get("index_text"),
        metadata=dict(metadata) if isinstance(metadata, dict) else {},
        embedding=point.get("vector") if isinstance(point.get("vector"), list) else None,
        embedding_model=payload.get("embedding_model"),
        embedding_dim=payload.get("embedding_dim"),
        sparse_terms=dict(sparse_terms) if isinstance(sparse_terms, dict) else {},
    )
