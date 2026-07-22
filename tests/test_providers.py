# 功能：验证 provider 工厂创建默认组件、真实服务 adapter 和可选 LLM 查询管线。
from __future__ import annotations

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.document_manager import DocumentManager
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM
from agent_mini.libs.reranker import LLMListwiseReranker, NoneReranker
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore
from agent_mini.providers import (
    ProviderConfigError,
    create_bm25,
    create_document_manager,
    create_embedding,
    create_llm,
    create_manifest_store,
    create_reranker,
    create_retrieval_pipeline,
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


def test_provider_factories_create_manifest_store_and_document_manager(tmp_path):
    settings = Settings(data_dir=tmp_path)

    manifest_store = create_manifest_store(settings)
    manager = create_document_manager(settings)

    assert isinstance(manifest_store, JsonIndexManifestStore)
    assert manifest_store.path == tmp_path / "db" / "manifests" / "index.json"
    assert isinstance(manager, DocumentManager)
    assert manager.vector_store is manager.ingestion_pipeline.vector_store
    assert manager.bm25 is manager.ingestion_pipeline.bm25
    assert manager.integrity_store is manager.ingestion_pipeline.integrity_store
    assert manager.manifest_store is manager.ingestion_pipeline.manifest_store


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


def test_retrieval_pipeline_does_not_create_llm_when_answer_synthesis_is_disabled(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        llm_provider="deepseek",
        llm_base_url="https://api.deepseek.com/v1",
        llm_api_key="llm-key",
        llm_model_id="deepseek-v4-pro",
        llm_answer_enabled=False,
    )

    pipeline = create_retrieval_pipeline(settings)

    assert pipeline.llm is None
    assert pipeline.enable_answer_synthesis is False


def test_retrieval_pipeline_creates_llm_when_answer_synthesis_is_enabled(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        llm_provider="deepseek",
        llm_base_url="https://api.deepseek.com/v1",
        llm_api_key="llm-key",
        llm_model_id="deepseek-v4-pro",
        llm_answer_enabled=True,
    )

    pipeline = create_retrieval_pipeline(settings)

    assert isinstance(pipeline.llm, OpenAICompatibleLLM)
    assert pipeline.enable_answer_synthesis is True


def test_provider_factory_creates_default_and_llm_rerankers(tmp_path):
    default_reranker = create_reranker(Settings(data_dir=tmp_path))
    llm_reranker = create_reranker(
        Settings(
            data_dir=tmp_path,
            reranker_provider="llm",
            llm_provider="deepseek",
            llm_base_url="https://api.deepseek.com/v1",
            llm_api_key="llm-key",
            llm_model_id="deepseek-v4-pro",
        )
    )

    assert isinstance(default_reranker, NoneReranker)
    assert isinstance(llm_reranker, LLMListwiseReranker)
