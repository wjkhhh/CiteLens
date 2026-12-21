# 功能：验证 provider 工厂创建默认组件、真实服务 adapter 和可选 LLM 查询管线。
from __future__ import annotations

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.document_manager import DocumentManager
from agent_mini.ingestion.image_caption_service import PdfImageCaptionService
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.loaders.pdf_parsers import (
    HybridPdfParser,
    MarkItDownPdfParser,
    PyMuPdfParser,
)
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pdf_images import PyMuPdfImageExtractor
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM
from agent_mini.libs.reranker import LLMListwiseReranker, NoneReranker
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore
from agent_mini.libs.vision.openai_compatible import OpenAICompatibleVisionCaptioner
from agent_mini.providers import (
    ProviderConfigError,
    create_bm25,
    create_document_manager,
    create_embedding,
    create_image_caption_service,
    create_ingestion_pipeline,
    create_llm,
    create_manifest_store,
    create_pdf_loader,
    create_reranker,
    create_retrieval_pipeline,
    create_vector_store,
    create_vision_captioner,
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
        embedding_max_retries=4,
        embedding_retry_backoff_seconds=0.25,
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
    assert embedding.max_retries == 4
    assert embedding.retry_backoff_seconds == 0.25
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


def test_retrieval_pipeline_receives_optional_rerank_no_answer_threshold(tmp_path):
    """Factory 忘记传递模型专属阈值时，真实配置不会产生拒答效果。"""
    settings = Settings(data_dir=tmp_path, no_answer_min_rerank_score=-3.0)

    pipeline = create_retrieval_pipeline(settings)

    assert pipeline.min_rerank_score == -3.0


def test_retrieval_pipeline_receives_reranker_fusion_rank_weight(tmp_path):
    settings = Settings(data_dir=tmp_path, reranker_fusion_rank_weight=0.6)

    pipeline = create_retrieval_pipeline(settings)

    assert pipeline.reranker_fusion_rank_weight == 0.6


def test_retrieval_pipeline_receives_scoped_query_expansion_settings(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        retrieval_query_expansion_profile="finance",
        retrieval_query_expansion_collections=("public-financebench",),
    )

    pipeline = create_retrieval_pipeline(settings)

    assert pipeline.query_expansion_profile == "finance"
    assert pipeline.query_expansion_collections == ("public-financebench",)


def test_retrieval_pipeline_receives_scoped_candidate_selection_settings(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        retrieval_candidate_selection_profile="finance_period",
        retrieval_candidate_selection_collections=("public-financebench",),
    )

    pipeline = create_retrieval_pipeline(settings)

    assert pipeline.candidate_selection_profile == "finance_period"
    assert pipeline.candidate_selection_collections == ("public-financebench",)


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


def test_provider_factory_returns_plain_pdf_loader_when_vision_is_disabled(tmp_path, monkeypatch):
    def reject_service_construction(_settings):
        raise AssertionError("disabled vision must not construct a caption service")

    monkeypatch.setattr(
        "agent_mini.providers.factory.create_image_caption_service",
        reject_service_construction,
    )

    loader = create_pdf_loader(Settings(data_dir=tmp_path))

    assert isinstance(loader, PdfLoader)
    assert loader.image_caption_extractor is None
    assert isinstance(loader._parsers[0], MarkItDownPdfParser)
    assert isinstance(loader._parsers[1], PyMuPdfParser)
    assert loader.parser_version == "pdf-loader-v2"


def test_provider_factory_selects_page_aware_pymupdf_parser(tmp_path):
    loader = create_pdf_loader(Settings(data_dir=tmp_path, pdf_parser="pymupdf"))

    assert len(loader._parsers) == 1
    assert isinstance(loader._parsers[0], PyMuPdfParser)
    assert loader.parser_version == "pdf-loader-v3:pymupdf"


def test_provider_factory_selects_hybrid_pdf_parser(tmp_path):
    loader = create_pdf_loader(Settings(data_dir=tmp_path, pdf_parser="hybrid"))

    assert len(loader._parsers) == 1
    assert isinstance(loader._parsers[0], HybridPdfParser)
    assert loader.parser_version == "pdf-loader-v4:hybrid"


def test_provider_factory_rejects_unknown_pdf_parser(tmp_path):
    with pytest.raises(ProviderConfigError, match="PDF parser"):
        create_pdf_loader(Settings(data_dir=tmp_path, pdf_parser="unsupported"))


@pytest.mark.parametrize(
    "provider",
    ["volcengine", "openai_compatible", "openai-compatible"],
)
def test_provider_factory_injects_vision_service_for_supported_aliases(tmp_path, provider):
    settings = Settings(
        data_dir=tmp_path,
        vision_enabled=True,
        vision_provider=provider,
        vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
        vision_model_id="vision-endpoint",
        vision_api_key="vision-key",
        vision_timeout=37,
        vision_max_images_per_pdf=23,
        vision_min_width=72,
        vision_min_height=80,
        vision_max_image_bytes=5_000_000,
        image_caption_max_chars=321,
    )

    captioner = create_vision_captioner(settings)
    service = create_image_caption_service(settings)
    loader = create_pdf_loader(settings)

    assert isinstance(captioner, OpenAICompatibleVisionCaptioner)
    assert captioner.base_url == "https://ark.cn-beijing.volces.com/api/v3"
    assert captioner.model == "vision-endpoint"
    assert captioner.timeout == 37
    assert captioner.max_caption_chars == 321
    assert isinstance(service, PdfImageCaptionService)
    assert isinstance(service.extractor, PyMuPdfImageExtractor)
    assert isinstance(service.captioner, OpenAICompatibleVisionCaptioner)
    assert service.max_images_per_pdf == 23
    assert service.min_width == 72
    assert service.min_height == 80
    assert service.max_image_bytes == 5_000_000
    assert isinstance(loader.image_caption_extractor, PdfImageCaptionService)


@pytest.mark.parametrize(
    ("overrides", "field_name"),
    [
        ({"vision_provider": "unsupported"}, "vision.provider"),
        ({"vision_provider": ""}, "vision.provider"),
        ({"vision_base_url": ""}, "vision.base_url"),
        ({"vision_model_id": ""}, "vision.model"),
        ({"vision_api_key": ""}, "vision.api_key"),
    ],
)
def test_provider_factory_rejects_invalid_enabled_vision_configuration(
    tmp_path, overrides, field_name
):
    values = {
        "data_dir": tmp_path,
        "vision_enabled": True,
        "vision_provider": "volcengine",
        "vision_base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "vision_model_id": "vision-endpoint",
        "vision_api_key": "vision-key",
        **overrides,
    }

    with pytest.raises(ProviderConfigError, match=field_name):
        create_vision_captioner(Settings(**values))


@pytest.mark.parametrize(
    "base_url",
    [
        "ftp://user:provider-secret@example.com/v1",
        "https://user:provider-secret@example.com/v1",
        "http://example.com/v1",
    ],
)
def test_provider_factory_wraps_invalid_vision_base_url_without_leaking_credentials(
    tmp_path, base_url
):
    settings = Settings(
        data_dir=tmp_path,
        vision_enabled=True,
        vision_provider="volcengine",
        vision_base_url=base_url,
        vision_model_id="vision-endpoint",
        vision_api_key="vision-key",
    )

    with pytest.raises(ProviderConfigError) as caught:
        create_vision_captioner(settings)

    assert "vision.base_url" in str(caught.value)
    assert "provider-secret" not in str(caught.value)


def test_provider_factory_accepts_volcengine_embedding_alias(tmp_path):
    embedding = create_embedding(
        Settings(
            data_dir=tmp_path,
            embedding_provider="volcengine",
            embedding_base_url="https://ark.cn-beijing.volces.com/api/v3",
            embedding_model="embedding-endpoint",
            embedding_api_key="embedding-key",
        )
    )

    assert isinstance(embedding, OpenAICompatibleEmbedding)
    assert embedding.base_url == "https://ark.cn-beijing.volces.com/api/v3"
    assert embedding.model == "embedding-endpoint"


@pytest.mark.parametrize(
    "provider",
    ["volcengine", "openai_compatible", "openai-compatible"],
)
@pytest.mark.parametrize(
    ("missing_field", "field_name"),
    [
        ("embedding_api_key", "embedding.api_key"),
        ("embedding_base_url", "embedding.base_url"),
        ("embedding_model", "embedding.model"),
    ],
)
def test_non_dashscope_embedding_requires_explicit_fields_before_adapter_construction(
    tmp_path,
    monkeypatch,
    provider,
    missing_field,
    field_name,
):
    values = {
        "data_dir": tmp_path,
        "embedding_provider": provider,
        "embedding_api_key": "embedding-key",
        "embedding_base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "embedding_model": "embedding-endpoint",
        missing_field: "",
    }

    def unexpected_adapter_construction(**_kwargs):
        raise AssertionError("invalid configuration must not construct the HTTP adapter")

    monkeypatch.setattr(
        "agent_mini.providers.factory.OpenAICompatibleEmbedding",
        unexpected_adapter_construction,
    )

    with pytest.raises(ProviderConfigError) as caught:
        create_embedding(Settings(**values))

    assert field_name in str(caught.value)


def test_dashscope_embedding_retains_default_url_and_model(tmp_path):
    embedding = create_embedding(
        Settings(
            data_dir=tmp_path,
            embedding_provider="dashscope",
            embedding_api_key="embedding-key",
            embedding_base_url="",
            embedding_model="",
        )
    )

    assert isinstance(embedding, OpenAICompatibleEmbedding)
    assert embedding.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert embedding.model == "text-embedding-v3"


def test_ingestion_pipeline_uses_pdf_loader_factory(tmp_path, monkeypatch):
    expected_loader = PdfLoader(converter=lambda _: "factory loader")
    monkeypatch.setattr(
        "agent_mini.providers.factory.create_pdf_loader",
        lambda _settings: expected_loader,
    )

    pipeline = create_ingestion_pipeline(Settings(data_dir=tmp_path))

    assert pipeline.loader is expected_loader


def test_hash_embedding_uses_cjk_bigrams_for_chinese_similarity():
    embedding = HashEmbedding(dimension=128)
    query_vec, related_vec, unrelated_vec = embedding.embed_texts(
        [
            "开放寻址哈希表为什么不能直接删除元素",
            "开放寻址哈希表不能直接删除元素，否则会导致线性探测提前结束",
            "澳大利亚袋鼠主要以青草和灌木嫩叶为食",
        ]
    )

    related_sim = sum(a * b for a, b in zip(query_vec, related_vec, strict=True))
    unrelated_sim = sum(a * b for a, b in zip(query_vec, unrelated_vec, strict=True))

    assert related_sim > unrelated_sim + 0.3
