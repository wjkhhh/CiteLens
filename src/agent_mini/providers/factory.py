# 功能：根据 Settings 创建项目内置与真实服务 provider，避免 CLI 和服务层重复初始化组件。
from __future__ import annotations

from agent_mini.config import Settings
from agent_mini.external_config import validate_external_url
from agent_mini.ingestion.document_manager import DocumentManager
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.image_caption_service import PdfImageCaptionService
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.loaders.pdf_parsers import (
    HybridPdfParser,
    MarkItDownPdfParser,
    PyMuPdfParser,
)
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pdf_images import PyMuPdfImageExtractor
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.ingestion.wal import JsonlIngestionWal
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM
from agent_mini.libs.reranker import (
    BaseReranker,
    CrossEncoderReranker,
    LLMListwiseReranker,
    NoneReranker,
)
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.libs.vector_store.qdrant import QdrantVectorStore
from agent_mini.libs.vision.base import BaseVisionCaptioner
from agent_mini.libs.vision.openai_compatible import OpenAICompatibleVisionCaptioner
from agent_mini.retrieval.pipeline import RetrievalPipeline


class ProviderConfigError(ValueError):
    """Raised when a configured provider is not available."""


def create_quality_evaluator(provider: str, settings: Settings) -> BaseQualityEvaluator | None:
    normalized = provider.strip().lower()
    if normalized == "none":
        return None
    if normalized not in {"ragas", "deepeval"}:
        raise ProviderConfigError(f"Unsupported quality provider: {provider}")
    _validate_quality_llm_settings(settings)
    if normalized == "ragas":
        _validate_quality_embedding_settings(settings)

    try:
        if normalized == "ragas":
            from agent_mini.libs.evaluator.ragas_quality import RagasQualityEvaluator

            return RagasQualityEvaluator(settings=settings)
        from agent_mini.libs.evaluator.deepeval_quality import DeepEvalQualityEvaluator

        return DeepEvalQualityEvaluator(settings=settings)
    except ImportError as exc:
        extra = "quality-ragas" if normalized == "ragas" else "quality-deepeval"
        raise ProviderConfigError(
            f"Quality provider '{normalized}' is unavailable; install agent-mini[{extra}]."
        ) from exc
    except Exception as exc:
        raise ProviderConfigError(f"Could not configure quality provider '{normalized}'.") from exc


def _validate_quality_llm_settings(settings: Settings) -> None:
    if not settings.llm_answer_enabled:
        raise ProviderConfigError("Quality evaluation requires answer generation to be enabled.")
    if settings.llm_provider.lower() not in {
        "deepseek",
        "openai_compatible",
        "openai-compatible",
    }:
        raise ProviderConfigError(
            f"Unsupported quality evaluation LLM provider: {settings.llm_provider}"
        )
    if not settings.llm_api_key:
        raise ProviderConfigError("Quality evaluation requires an LLM API key.")
    if not settings.llm_base_url:
        raise ProviderConfigError("Quality evaluation requires an LLM base URL.")
    if not settings.llm_model_id:
        raise ProviderConfigError("Quality evaluation requires an LLM model.")


def _validate_quality_embedding_settings(settings: Settings) -> None:
    if settings.embedding_provider.lower() not in {
        "dashscope",
        "openai_compatible",
        "openai-compatible",
    }:
        raise ProviderConfigError(
            f"Ragas quality evaluation requires an OpenAI-compatible embedding provider, "
            f"not: {settings.embedding_provider}"
        )
    if not settings.embedding_api_key:
        raise ProviderConfigError("Ragas quality evaluation requires an embedding API key.")
    if not settings.embedding_base_url:
        raise ProviderConfigError("Ragas quality evaluation requires an embedding base URL.")
    if not settings.embedding_model:
        raise ProviderConfigError("Ragas quality evaluation requires an embedding model.")


def create_embedding(settings: Settings) -> BaseEmbedding:
    provider = settings.embedding_provider.strip().lower()
    if provider == "hash":
        return HashEmbedding(dimension=settings.embedding_dimension)
    if provider == "dashscope":
        model = settings.embedding_model or "text-embedding-v3"
        base_url = (
            settings.embedding_base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
    elif provider in {"volcengine", "openai_compatible", "openai-compatible"}:
        for value, field_name in (
            (settings.embedding_api_key, "embedding.api_key"),
            (settings.embedding_base_url, "embedding.base_url"),
            (settings.embedding_model, "embedding.model"),
        ):
            if not value.strip():
                raise ProviderConfigError(
                    f"{field_name} is required for embedding provider {provider!r}."
                )
        model = settings.embedding_model
        base_url = settings.embedding_base_url
    else:
        raise ProviderConfigError(f"Unsupported embedding provider: {settings.embedding_provider}")

    return OpenAICompatibleEmbedding(
        api_key=settings.embedding_api_key,
        base_url=base_url,
        model=model,
        dimension=settings.embedding_dimension,
        batch_size=settings.embedding_batch_size,
        timeout=settings.embedding_timeout,
        max_retries=settings.embedding_max_retries,
        retry_backoff_seconds=settings.embedding_retry_backoff_seconds,
    )


def create_vision_captioner(
    settings: Settings,
    *,
    model: str | None = None,
    caption_prompt: str | None = None,
) -> BaseVisionCaptioner | None:
    if not settings.vision_enabled:
        return None

    provider = settings.vision_provider.strip().lower()
    if not provider:
        raise ProviderConfigError("vision.provider is required when vision is enabled.")
    if provider not in {"volcengine", "openai_compatible", "openai-compatible"}:
        raise ProviderConfigError(f"Unsupported vision.provider: {settings.vision_provider}")
    if not settings.vision_base_url.strip():
        raise ProviderConfigError("vision.base_url is required when vision is enabled.")
    effective_model = model if model is not None else settings.vision_model_id
    if not effective_model.strip():
        raise ProviderConfigError("vision.model is required when vision is enabled.")
    if not settings.vision_api_key.strip():
        raise ProviderConfigError("vision.api_key is required when vision is enabled.")
    try:
        base_url = validate_external_url(settings.vision_base_url, field_name="vision.base_url")
    except ValueError as exc:
        raise ProviderConfigError("Invalid vision.base_url configuration.") from exc

    return OpenAICompatibleVisionCaptioner(
        api_key=settings.vision_api_key,
        base_url=base_url,
        model=effective_model,
        timeout=settings.vision_timeout,
        max_caption_chars=settings.image_caption_max_chars,
        caption_prompt=caption_prompt,
    )


def create_image_caption_service(settings: Settings) -> PdfImageCaptionService | None:
    captioner = create_vision_captioner(settings)
    if captioner is None:
        return None
    return PdfImageCaptionService(
        extractor=PyMuPdfImageExtractor(),
        captioner=captioner,
        max_images_per_pdf=settings.vision_max_images_per_pdf,
        min_width=settings.vision_min_width,
        min_height=settings.vision_min_height,
        max_image_bytes=settings.vision_max_image_bytes,
    )


def create_pdf_loader(settings: Settings) -> PdfLoader:
    parser = settings.pdf_parser.strip().lower()
    if parser == "markitdown":
        parsers = [MarkItDownPdfParser(), PyMuPdfParser()]
        parser_version = "pdf-loader-v2"
    elif parser == "pymupdf":
        parsers = [PyMuPdfParser()]
        parser_version = "pdf-loader-v3:pymupdf"
    elif parser == "hybrid":
        parsers = [HybridPdfParser()]
        parser_version = "pdf-loader-v4:hybrid"
    else:
        raise ProviderConfigError(f"Unsupported PDF parser: {settings.pdf_parser}")

    service = None
    if settings.vision_enabled:
        service = create_image_caption_service(settings)
        if service is None:
            raise ProviderConfigError("Vision caption service could not be configured.")
    return PdfLoader(
        parsers=parsers,
        image_caption_extractor=service,
        parser_version=parser_version,
    )


def create_vector_store(settings: Settings) -> BaseVectorStore:
    provider = settings.vector_store_provider.lower()
    if provider == "local_chroma":
        return ChromaStore(settings.data_dir / "db" / "chroma")
    if provider == "qdrant":
        return QdrantVectorStore(
            url=settings.qdrant_url,
            collection=settings.qdrant_collection,
            vector_size=settings.qdrant_vector_size,
            distance=settings.qdrant_distance,
            api_key=settings.qdrant_api_key,
            timeout=settings.qdrant_timeout,
        )
    raise ProviderConfigError(
        f"Unsupported vector store provider: {settings.vector_store_provider}"
    )


def create_bm25(settings: Settings) -> BM25Indexer:
    provider = settings.sparse_store_provider.lower()
    if provider == "bm25":
        return BM25Indexer(settings.data_dir / "db" / "bm25")
    raise ProviderConfigError(
        f"Unsupported sparse store provider: {settings.sparse_store_provider}"
    )


def create_manifest_store(settings: Settings) -> JsonIndexManifestStore:
    return JsonIndexManifestStore(settings.data_dir / "db" / "manifests" / "index.json")


def create_ingestion_wal(settings: Settings) -> JsonlIngestionWal:
    return JsonlIngestionWal(settings.data_dir / "db" / "ingestion.wal.jsonl")


def create_llm(settings: Settings, *, timeout: int | None = None) -> BaseLLM:
    provider = settings.llm_provider.lower()
    if provider in {"deepseek", "openai_compatible", "openai-compatible"}:
        base_url = settings.llm_base_url or "https://api.deepseek.com/v1"
        return OpenAICompatibleLLM(
            api_key=settings.llm_api_key,
            base_url=base_url,
            model=settings.llm_model_id,
            timeout=timeout if timeout is not None else settings.llm_timeout,
        )
    raise ProviderConfigError(f"Unsupported LLM provider: {settings.llm_provider}")


def create_reranker(settings: Settings) -> BaseReranker:
    """Create the configured reranker without changing the default offline path."""
    provider = settings.reranker_provider.lower()
    if provider == "none":
        return NoneReranker()
    if provider in {"llm", "openai_compatible", "openai-compatible"}:
        return LLMListwiseReranker(create_llm(settings, timeout=settings.reranker_timeout_seconds))
    if provider in {"cross_encoder", "cross-encoder", "crossencoder"}:
        return CrossEncoderReranker(
            model_name=settings.reranker_model,
            max_length=settings.reranker_max_length,
        )
    raise ProviderConfigError(f"Unsupported reranker provider: {settings.reranker_provider}")


def create_ingestion_pipeline(settings: Settings) -> IngestionPipeline:
    return IngestionPipeline(
        loader=create_pdf_loader(settings),
        splitter=RecursiveSplitter(
            chunk_size=settings.ingestion_chunk_size,
            chunk_overlap=settings.ingestion_chunk_overlap,
        ),
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        integrity_store=SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3"),
        manifest_store=create_manifest_store(settings),
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
        transaction_wal=create_ingestion_wal(settings),
        include_image_captions=settings.image_captions_include_in_retrieval,
        max_caption_chars=settings.image_caption_max_chars,
    )


def create_retrieval_pipeline(
    settings: Settings,
    *,
    reranker: BaseReranker | None = None,
) -> RetrievalPipeline:
    llm = create_llm(settings) if settings.llm_answer_enabled else None
    resolved_reranker = reranker if reranker is not None else create_reranker(settings)
    return RetrievalPipeline(
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        min_score=settings.no_answer_min_score,
        min_rerank_score=settings.no_answer_min_rerank_score,
        min_sources=settings.no_answer_min_sources,
        citation_required=settings.citation_required,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        rrf_rank_constant=settings.retrieval_rrf_rank_constant,
        dense_weight=settings.retrieval_dense_weight,
        sparse_weight=settings.retrieval_sparse_weight,
        query_expansion_profile=settings.retrieval_query_expansion_profile,
        query_expansion_collections=settings.retrieval_query_expansion_collections,
        candidate_selection_profile=settings.retrieval_candidate_selection_profile,
        candidate_selection_collections=settings.retrieval_candidate_selection_collections,
        reranker=resolved_reranker,
        rerank_top_m=settings.reranker_top_m,
        reranker_fusion_rank_weight=settings.reranker_fusion_rank_weight,
        rerank_timeout_seconds=settings.reranker_timeout_seconds,
        rerank_failure_threshold=settings.reranker_failure_threshold,
        rerank_cooldown_seconds=settings.reranker_cooldown_seconds,
        trace_logger=JsonlTraceLogger(settings.log_dir / "query_trace.jsonl"),
        llm=llm,
        enable_answer_synthesis=settings.llm_answer_enabled,
    )


def create_document_manager(settings: Settings) -> DocumentManager:
    vector_store = create_vector_store(settings)
    bm25 = create_bm25(settings)
    integrity_store = SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3")
    manifest_store = create_manifest_store(settings)
    ingestion_pipeline = IngestionPipeline(
        loader=create_pdf_loader(settings),
        splitter=RecursiveSplitter(
            chunk_size=settings.ingestion_chunk_size,
            chunk_overlap=settings.ingestion_chunk_overlap,
        ),
        embedding=create_embedding(settings),
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
        transaction_wal=create_ingestion_wal(settings),
        include_image_captions=settings.image_captions_include_in_retrieval,
        max_caption_chars=settings.image_caption_max_chars,
    )
    return DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        ingestion_pipeline=ingestion_pipeline,
    )
