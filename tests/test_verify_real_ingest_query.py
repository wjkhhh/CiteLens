# 功能：验证真实服务 ingest/query 验证脚本的 CLI 跳过逻辑和可注入验证流。
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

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
    vector_store = ChromaStore(tmp_path / "chroma")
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
    assert result.citation_count >= 1
    assert result.ingestion_trace_exists
    assert result.query_trace_exists
    assert result.cleanup_deleted == result.chunk_count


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
