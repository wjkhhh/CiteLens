# 功能：验证真实服务 ingest/query 验证脚本的 CLI 跳过逻辑和可注入验证流。
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore

SCRIPT_PATH = Path("scripts/verify_real_ingest_query.py")


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_real_ingest_query", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TrackingChromaStore(ChromaStore):
    def __init__(self, path):
        super().__init__(path)
        self.deleted_id_batches = []
        self.metadata_delete_filters = []
        self.written_ids = set()

    def upsert(self, records):
        self.written_ids.update(record.chunk_id for record in records)
        return super().upsert(records)

    def delete_by_ids(self, ids):
        self.deleted_id_batches.append(list(ids))
        return super().delete_by_ids(ids)

    def delete_by_metadata(self, filters):
        self.metadata_delete_filters.append(dict(filters))
        return super().delete_by_metadata(filters)


class CleanupFailingStore(TrackingChromaStore):
    def delete_by_metadata(self, filters):
        raise RuntimeError("SECRET_CLEANUP_RESPONSE_BODY")


class FailingSecondQueryChromaStore(TrackingChromaStore):
    def __init__(self, path):
        super().__init__(path)
        self.query_count = 0

    def query(self, vector, *, top_k, filters=None):
        self.query_count += 1
        if self.query_count == 2:
            raise RuntimeError("second retrieval failed")
        return super().query(vector, top_k=top_k, filters=filters)


class FailingSecondQueryCleanupStore(FailingSecondQueryChromaStore):
    def delete_by_metadata(self, filters):
        raise RuntimeError("SECRET_CLEANUP_RESPONSE_BODY")


def test_main_skips_when_real_ingest_query_providers_are_not_configured(
    monkeypatch,
    capsys,
):
    module = _load_script_module()
    monkeypatch.setattr(module.Settings, "load", lambda _: Settings())

    exit_code = module.main([])

    assert exit_code == 0
    assert "SKIP: Real ingest/query" in capsys.readouterr().out


def test_verify_ingest_query_runs_pipeline_with_injected_real_provider_factories(
    tmp_path,
    monkeypatch,
):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )
    vector_store = TrackingChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(module, "create_bm25", lambda _: bm25)

    result = module.verify_ingest_query(
        settings,
        collection="agent-mini-real-test",
        query="agent-mini validates what?",
        text="agent-mini validates real ingest query with citations and trace files.",
    )

    assert result.chunk_count >= 1
    assert result.vector_count == result.chunk_count
    assert result.bm25_count == result.chunk_count
    assert result.result_count >= 1
    assert result.citation_count >= 1
    assert result.ingestion_trace_exists
    assert result.query_trace_exists
    missing_ids = [
        chunk_id
        for chunk_ids in result.repair_before_missing_vector_ids.values()
        for chunk_id in chunk_ids
    ]
    assert len(missing_ids) == 1
    assert [ids for ids in vector_store.deleted_id_batches if ids] == [missing_ids]
    assert result.repair_result_statuses == ["rebuilt"]
    assert result.repair_after_consistent is True
    assert result.second_result_count >= 1
    assert vector_store.metadata_delete_filters == [
        {"collection": result.collection, "source": result.source_path}
    ]
    assert result.cleanup_deleted == result.chunk_count
    assert vector_store.get_by_ids(sorted(vector_store.written_ids)) == []


def test_verify_ingest_query_scopes_ids_and_cleanup_per_run(tmp_path, monkeypatch):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )
    vector_store = TrackingChromaStore(tmp_path / "shared-chroma")
    bm25 = BM25Indexer(tmp_path / "shared-bm25")

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(module, "create_bm25", lambda _: bm25)

    first = module.verify_ingest_query(
        settings,
        collection="shared-real-test",
        run_id="run-one",
        query="agent-mini validates what?",
        text="agent-mini validates run one with isolated ids.",
        cleanup=False,
    )
    first_ids = set(vector_store.written_ids)
    second = module.verify_ingest_query(
        settings,
        collection="shared-real-test",
        run_id="run-two",
        query="agent-mini validates what?",
        text="agent-mini validates run two with isolated ids.",
        cleanup=False,
    )
    second_ids = set(vector_store.written_ids) - first_ids

    assert first_ids
    assert second_ids
    assert first_ids.isdisjoint(second_ids)
    assert all("run-one" in chunk_id for chunk_id in first_ids)
    assert all("run-two" in chunk_id for chunk_id in second_ids)
    assert first.source_path != second.source_path

    deleted = vector_store.delete_by_metadata(
        {"collection": first.collection, "source": first.source_path}
    )

    assert deleted == first.chunk_count
    assert vector_store.get_by_ids(sorted(first_ids)) == []
    assert {record.chunk_id for record in vector_store.get_by_ids(sorted(second_ids))} == second_ids


def test_verify_ingest_query_cleans_vectors_when_second_retrieval_fails(
    tmp_path,
    monkeypatch,
):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )
    vector_store = FailingSecondQueryChromaStore(tmp_path / "failing-chroma")

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(
        module,
        "create_bm25",
        lambda _: BM25Indexer(tmp_path / "failing-bm25"),
    )

    with pytest.raises(RuntimeError, match="second retrieval failed"):
        module.verify_ingest_query(
            settings,
            collection="agent-mini-real-test",
            query="agent-mini validates what?",
            text="agent-mini validates cleanup after a failed second retrieval.",
        )

    assert vector_store.metadata_delete_filters
    assert vector_store.get_by_ids(sorted(vector_store.written_ids)) == []


def test_verify_ingest_query_preserves_primary_error_when_cleanup_fails(tmp_path, monkeypatch):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )
    vector_store = FailingSecondQueryCleanupStore(tmp_path / "primary-failure")

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(
        module,
        "create_bm25",
        lambda _: BM25Indexer(tmp_path / "primary-bm25"),
    )

    with pytest.raises(RuntimeError, match="second retrieval failed") as caught:
        module.verify_ingest_query(
            settings,
            collection="agent-mini-real-test",
            query="agent-mini validates what?",
            text="agent-mini validates cleanup after a failed second retrieval.",
        )

    assert "SECRET_CLEANUP_RESPONSE_BODY" not in str(caught.value)
    assert caught.value.__notes__ == ["Validation cleanup failed: RuntimeError"]


def test_verify_ingest_query_reports_cleanup_failure_safely(tmp_path, monkeypatch):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )
    vector_store = CleanupFailingStore(tmp_path / "cleanup-failure")

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(
        module,
        "create_bm25",
        lambda _: BM25Indexer(tmp_path / "cleanup-bm25"),
    )

    with pytest.raises(module.VerificationCleanupError) as caught:
        module.verify_ingest_query(
            settings,
            collection="agent-mini-real-test",
            query="agent-mini validates what?",
            text="agent-mini validates cleanup failure safely.",
        )

    assert str(caught.value) == "Validation cleanup failed: RuntimeError"
    assert "SECRET_CLEANUP_RESPONSE_BODY" not in str(caught.value)
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert "SECRET_CLEANUP_RESPONSE_BODY" in str(caught.value.__cause__)


def test_main_reports_repair_and_second_retrieval_passes(tmp_path, monkeypatch, capsys):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )

    monkeypatch.setattr(module.Settings, "load", lambda _: settings)
    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(
        module,
        "create_vector_store",
        lambda _: ChromaStore(tmp_path / "success-chroma"),
    )
    monkeypatch.setattr(
        module,
        "create_bm25",
        lambda _: BM25Indexer(tmp_path / "success-bm25"),
    )

    exit_code = module.main(["--collection", "agent-mini-real-test"])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "PASS: Real ingest/query" in output
    assert "PASS: Repair" in output
    assert "before_missing_vector_ids=" in output
    assert "after_consistent=True" in output
    assert "statuses=['rebuilt']" in output
    assert "PASS: Second retrieval" in output
    assert "PASS: Trace" in output
    assert "PASS: Cleanup" in output


def test_main_fails_when_cleanup_leaves_written_vectors(tmp_path, monkeypatch, capsys):
    module = _load_script_module()
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-test",
        qdrant_vector_size=8,
        no_answer_min_score=0.0,
    )

    class LeakyStore(ChromaStore):
        def delete_by_metadata(self, filters):
            return 0

    monkeypatch.setattr(module.Settings, "load", lambda _: settings)
    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: LeakyStore(tmp_path / "leaky"))
    monkeypatch.setattr(module, "create_bm25", lambda _: BM25Indexer(tmp_path / "bm25"))

    exit_code = module.main(["--collection", "agent-mini-real-test"])

    assert exit_code == 1
    assert "FAIL: Real ingest/query" in capsys.readouterr().out
