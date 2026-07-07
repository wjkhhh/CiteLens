# 功能：验证 provider 工厂层能按 Settings 创建默认本地组件和真实服务 adapter。
from __future__ import annotations

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore
from agent_mini.providers import (
    ProviderConfigError,
    create_bm25,
    create_embedding,
    create_llm,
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


def test_provider_factories_create_real_service_adapters(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        embedding_provider="dashscope",
        embedding_model="text-embedding-v3",
        embedding_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        embedding_api_key="embed-key",
        embedding_dimension=1024,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_api_key="",
        qdrant_collection="external_vectors",
        qdrant_vector_size=1024,
        llm_provider="deepseek",
        llm_base_url="https://api.deepseek.com/v1",
        llm_api_key="llm-key",
        llm_model_id="deepseek-v4-pro",
    )

    embedding = create_embedding(settings)
    vector_store = create_vector_store(settings)
    llm = create_llm(settings)

    assert isinstance(embedding, OpenAICompatibleEmbedding)
    assert embedding.model == "text-embedding-v3"
    assert isinstance(vector_store, QdrantVectorStore)
    assert vector_store.collection == "external_vectors"
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm.model == "deepseek-v4-pro"
