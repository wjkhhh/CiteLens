# 功能：验证 provider 工厂层能按 Settings 创建默认内置组件并拒绝未知 provider。
from __future__ import annotations

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.providers import (
    ProviderConfigError,
    create_bm25,
    create_embedding,
    create_vector_store,
)


def test_provider_factories_create_default_local_components(tmp_path):
    settings = Settings(data_dir=tmp_path)

    embedding = create_embedding(settings)
    vector_store = create_vector_store(settings)
    bm25 = create_bm25(settings)

    assert isinstance(embedding, HashEmbedding)
    assert isinstance(vector_store, ChromaStore)
    assert vector_store.persist_dir == tmp_path / "db" / "chroma"
    assert isinstance(bm25, BM25Indexer)
    assert bm25.persist_dir == tmp_path / "db" / "bm25"


def test_provider_factories_reject_unknown_names(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        embedding_provider="not-real",
        vector_store_provider="missing",
        sparse_store_provider="ghost",
    )

    with pytest.raises(ProviderConfigError, match="embedding"):
        create_embedding(settings)
    with pytest.raises(ProviderConfigError, match="vector"):
        create_vector_store(settings)
    with pytest.raises(ProviderConfigError, match="sparse"):
        create_bm25(settings)
