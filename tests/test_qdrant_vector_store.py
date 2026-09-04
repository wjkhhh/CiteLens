# 功能：验证 Qdrant 向量存储 adapter 对 BaseVectorStore 契约的 REST 映射。
from __future__ import annotations

import pytest

from agent_mini.core.types import ChunkRecord
from agent_mini.libs.http import JsonHttpError
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore, _qdrant_point_id


class FakeJsonHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, method, url, *, headers=None, payload=None, timeout=30):
        self.requests.append(
            {"method": method, "url": url, "headers": headers or {}, "payload": payload}
        )
        response = self.responses.pop(0) if self.responses else {"result": {}}
        if isinstance(response, Exception):
            raise response
        return response


def test_qdrant_vector_store_upsert_query_get_and_delete_use_rest_contract():
    http = FakeJsonHttpClient(
        [
            {"result": {"status": "green"}},
            {"result": {"operation_id": 1}},
            {
                "result": [
                    {
                        "id": "chunk-1",
                        "score": 0.9,
                        "payload": {
                            "text": "Alpha text",
                            "index_text": "Alpha text\n\n[Image caption] Diagram",
                            "metadata": {"collection": "manuals", "source": "a.pdf"},
                            "embedding_model": "dashscope:text-embedding-v3",
                            "embedding_dim": 2,
                        },
                    }
                ]
            },
            {
                "result": [
                    {
                        "id": "chunk-1",
                        "vector": [0.1, 0.2],
                        "payload": {
                            "text": "Alpha text",
                            "index_text": "Alpha text\n\n[Image caption] Diagram",
                            "metadata": {"collection": "manuals", "source": "a.pdf"},
                            "embedding_model": "dashscope:text-embedding-v3",
                            "embedding_dim": 2,
                            "sparse_terms": {"alpha": 1.0},
                        },
                    }
                ]
            },
            {"result": {"count": 1}},
            {"result": {"operation_id": 2}},
        ]
    )
    store = QdrantVectorStore(
        url="http://localhost:6333",
        collection="external_vectors",
        vector_size=2,
        api_key="qdrant-key",
        http=http,
    )
    record = ChunkRecord(
        chunk_id="chunk-1",
        text="Alpha text",
        index_text="Alpha text\n\n[Image caption] Diagram",
        metadata={"collection": "manuals", "source": "a.pdf"},
        embedding=[0.1, 0.2],
        embedding_model="dashscope:text-embedding-v3",
        embedding_dim=2,
        sparse_terms={"alpha": 1.0},
    )

    assert store.upsert([record]) == 1
    results = store.query([0.1, 0.2], top_k=1, filters={"collection": "manuals"})
    fetched = store.get_by_ids(["chunk-1"])
    assert store.delete_by_metadata({"collection": "manuals"}) == 1

    assert results[0].chunk_id == "chunk-1"
    assert results[0].dense_score == 0.9
    assert fetched[0] == record
    assert http.requests[0]["method"] == "GET"
    assert http.requests[0]["url"].endswith("/collections/external_vectors")
    assert http.requests[1]["method"] == "PUT"
    assert http.requests[1]["url"].endswith("/points?wait=true")
    assert http.requests[1]["payload"]["points"][0]["payload"]["index_text"] == record.index_text
    assert http.requests[2]["payload"]["filter"]["must"][0]["key"] == "metadata.collection"
    assert http.requests[4]["method"] == "POST"
    assert http.requests[4]["url"].endswith("/points/count")
    assert http.requests[5]["method"] == "POST"
    assert http.requests[5]["url"].endswith("/points/delete?wait=true")


def test_qdrant_upsert_creates_a_missing_collection_before_writing_points():
    http = FakeJsonHttpClient(
        [
            JsonHttpError(reason="http_error", host="localhost", status_code=404),
            {"result": True},
            {"result": {"operation_id": 1}},
        ]
    )
    store = QdrantVectorStore(
        url="http://localhost:6333",
        collection="new_collection",
        vector_size=2,
        http=http,
    )
    record = ChunkRecord(
        chunk_id="chunk-1",
        text="Alpha text",
        metadata={"collection": "manuals"},
        embedding=[0.1, 0.2],
    )

    assert store.upsert([record]) == 1
    assert [request["method"] for request in http.requests] == ["GET", "PUT", "PUT"]
    assert http.requests[1]["url"].endswith("/collections/new_collection")
    assert http.requests[1]["payload"] == {"vectors": {"size": 2, "distance": "Cosine"}}
    assert http.requests[2]["url"].endswith("/collections/new_collection/points?wait=true")


def test_qdrant_ensure_collection_does_not_mask_non_404_errors():
    http = FakeJsonHttpClient(
        [JsonHttpError(reason="http_error", host="localhost", status_code=401)]
    )
    store = QdrantVectorStore(
        url="http://localhost:6333",
        collection="protected",
        vector_size=2,
        http=http,
    )

    with pytest.raises(JsonHttpError) as exc_info:
        store.ensure_collection()

    assert exc_info.value.status_code == 401
    assert len(http.requests) == 1


@pytest.mark.parametrize("payload", [{}, {"chunk_id": "wrong-chunk"}])
def test_qdrant_can_delete_exact_chunk_ids_without_trusting_payload(payload):
    actual_point_id = _qdrant_point_id("chunk-1")
    http = FakeJsonHttpClient(
        [
            {
                "result": {
                    "points": [{"id": actual_point_id, "payload": payload}],
                    "next_page_offset": None,
                }
            },
            {"result": {"operation_id": 2}},
        ]
    )
    store = QdrantVectorStore(
        url="http://localhost:6333",
        collection="external_vectors",
        vector_size=2,
        http=http,
    )

    assert store.delete_by_ids(["chunk-1", "missing"]) == 1
    scroll_request = http.requests[0]
    exact_delete = http.requests[-1]
    assert scroll_request["method"] == "POST"
    assert scroll_request["url"].endswith("/points/scroll")
    assert scroll_request["payload"]["filter"] == {
        "must": [{"has_id": [actual_point_id, _qdrant_point_id("missing")]}]
    }
    assert exact_delete["method"] == "POST"
    assert exact_delete["url"].endswith("/points/delete?wait=true")
    assert exact_delete["payload"] == {"points": [actual_point_id]}


def test_qdrant_delete_by_ids_is_idempotent_when_collection_is_missing():
    http = FakeJsonHttpClient(
        [JsonHttpError(reason="http_error", host="localhost", status_code=404)]
    )
    store = QdrantVectorStore(
        url="http://localhost:6333",
        collection="missing_collection",
        vector_size=2,
        http=http,
    )

    assert store.delete_by_ids(["chunk-1"]) == 0
    assert len(http.requests) == 1
    assert http.requests[0]["url"].endswith("/points/scroll")


def test_qdrant_vector_store_rejects_remote_http_url():
    with pytest.raises(ValueError):
        QdrantVectorStore(
            url="http://qdrant.example:6333",
            collection="external_vectors",
            vector_size=2,
        )
