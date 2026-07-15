# 功能：验证 Qdrant 向量存储 adapter 对 BaseVectorStore 契约的 REST 映射。
from __future__ import annotations

from agent_mini.core.types import ChunkRecord
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore, _qdrant_point_id


class FakeJsonHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, method, url, *, headers=None, payload=None, timeout=30):
        self.requests.append(
            {"method": method, "url": url, "headers": headers or {}, "payload": payload}
        )
        return self.responses.pop(0) if self.responses else {"result": {}}


def test_qdrant_vector_store_upsert_query_get_and_delete_use_rest_contract():
    http = FakeJsonHttpClient(
        [
            {"result": {"operation_id": 1}},
            {
                "result": [
                    {
                        "id": "chunk-1",
                        "score": 0.9,
                        "payload": {
                            "text": "Alpha text",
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
    assert http.requests[0]["method"] == "PUT"
    assert http.requests[0]["url"].endswith("/points?wait=true")
    assert http.requests[1]["payload"]["filter"]["must"][0]["key"] == "metadata.collection"
    assert http.requests[3]["method"] == "POST"
    assert http.requests[3]["url"].endswith("/points/count")
    assert http.requests[4]["method"] == "POST"
    assert http.requests[4]["url"].endswith("/points/delete?wait=true")


def test_qdrant_can_delete_exact_chunk_ids():
    http = FakeJsonHttpClient(
        [
            {
                "result": [
                    {
                        "id": _qdrant_point_id("chunk-1"),
                        "vector": [0.1, 0.2],
                        "payload": {
                            "chunk_id": "chunk-1",
                            "text": "Alpha text",
                            "metadata": {"collection": "manuals"},
                        },
                    }
                ]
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
    exact_delete = http.requests[-1]
    assert exact_delete["method"] == "POST"
    assert exact_delete["url"].endswith("/points/delete?wait=true")
    assert exact_delete["payload"] == {"points": [_qdrant_point_id("chunk-1")]}
