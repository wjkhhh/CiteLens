# 功能：验证 Qdrant 迁移在重复数据、非空目标和部分失败时保持 fail-closed。
from __future__ import annotations

import pytest

from agent_mini.evaluation.qdrant_index_migration import migrate_qdrant_index


def _point(chunk_id, *, document_id="doc", source="report.pdf"):
    return {
        "id": chunk_id,
        "vector": [0.1, 0.2],
        "payload": {
            "chunk_id": chunk_id,
            "text": "text",
            "metadata": {
                "document_id": document_id,
                "source": source,
                "page": "1",
            },
            "sparse_terms": {},
        },
    }


class _Http:
    def __init__(self, pages):
        self.pages = iter(pages)

    def request_json(self, *args, **kwargs):
        del args, kwargs
        return next(self.pages)


class _Store:
    collection = "target"
    vector_size = 2
    api_key = ""

    def __init__(self, records=None, *, fail=False):
        self.records = list(records or [])
        self.fail = fail
        self.deleted = []

    def upsert(self, records):
        if self.fail:
            raise RuntimeError("write failed")
        self.records.extend(records)
        return len(records)

    def count(self):
        return len({record.chunk_id for record in self.records})

    def delete_by_ids(self, ids):
        self.deleted.extend(ids)
        wanted = set(ids)
        self.records = [record for record in self.records if record.chunk_id not in wanted]
        return len(wanted)


class _Manifests:
    def __init__(self, manifests=None):
        self.manifests = list(manifests or [])

    def upsert(self, manifest):
        self.manifests.append(manifest)

    def list_all(self):
        return list(self.manifests)

    def delete(self, document_id):
        self.manifests = [m for m in self.manifests if m.document_id != document_id]
        return True


def _page(points, offset=None):
    return {"result": {"points": points, "next_page_offset": offset}}


def _migrate(http, target=None, bm25=None, manifests=None):
    return migrate_qdrant_index(
        source_url="http://localhost:6333",
        source_collection="source",
        target_store=target or _Store(),
        bm25=bm25 or _Store(),
        manifest_store=manifests or _Manifests(),
        logical_collection="finance",
        http=http,
        batch_size=1,
    )


def test_rejects_non_empty_local_or_vector_target_before_reading_source():
    with pytest.raises(ValueError, match="empty"):
        _migrate(_Http([]), target=_Store([type("R", (), {"chunk_id": "old"})()]))
    with pytest.raises(ValueError, match="empty"):
        _migrate(_Http([]), bm25=_Store([type("R", (), {"chunk_id": "old"})()]))
    with pytest.raises(ValueError, match="empty"):
        _migrate(_Http([]), manifests=_Manifests([object()]))


def test_rejects_duplicate_chunk_ids_before_any_write():
    target = _Store()
    bm25 = _Store()
    http = _Http([_page([_point("same")], "next"), _page([_point("same")])])

    with pytest.raises(ValueError, match="Duplicate chunk_id"):
        _migrate(http, target=target, bm25=bm25)

    assert target.records == []
    assert bm25.records == []


def test_rejects_document_id_mapped_to_multiple_sources_before_write():
    target = _Store()
    http = _Http(
        [
            _page([_point("a", source="a.pdf")], "next"),
            _page([_point("b", source="b.pdf")]),
        ]
    )

    with pytest.raises(ValueError, match="multiple sources"):
        _migrate(http, target=target)

    assert target.records == []


def test_rejects_repeated_page_offset_instead_of_looping():
    http = _Http([_page([_point("a")], "same"), _page([_point("b")], "same")])

    with pytest.raises(ValueError, match="Repeated Qdrant page offset"):
        _migrate(http)


def test_rolls_back_target_and_sparse_records_when_later_write_fails():
    target = _Store()
    bm25 = _Store(fail=True)
    manifests = _Manifests()

    with pytest.raises(RuntimeError, match="write failed"):
        _migrate(_Http([_page([_point("a")])]), target, bm25, manifests)

    assert target.records == []
    assert target.deleted == ["a"]
    assert manifests.manifests == []
