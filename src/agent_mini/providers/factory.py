# 功能：根据 Settings 创建项目内置 provider，避免 CLI 和服务层重复初始化组件。
from __future__ import annotations

from agent_mini.config import Settings
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.libs.vector_store.base import BaseVectorStore
from agent_mini.libs.vector_store.chroma import ChromaStore
from agent_mini.retrieval.pipeline import RetrievalPipeline


class ProviderConfigError(ValueError):
    """Raised when a configured provider is not available."""


def create_embedding(settings: Settings) -> BaseEmbedding:
    provider = settings.embedding_provider.lower()
    if provider == "hash":
        return HashEmbedding(dimension=settings.embedding_dimension)
    raise ProviderConfigError(f"Unsupported embedding provider: {settings.embedding_provider}")


def create_vector_store(settings: Settings) -> BaseVectorStore:
    provider = settings.vector_store_provider.lower()
    if provider == "local_chroma":
        return ChromaStore(settings.data_dir / "db" / "chroma")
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


def create_ingestion_pipeline(settings: Settings) -> IngestionPipeline:
    return IngestionPipeline(
        loader=PdfLoader(),
        splitter=RecursiveSplitter(),
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        integrity_store=SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3"),
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
    )


def create_retrieval_pipeline(settings: Settings) -> RetrievalPipeline:
    return RetrievalPipeline(
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        min_score=settings.no_answer_min_score,
        min_sources=settings.no_answer_min_sources,
        citation_required=settings.citation_required,
        trace_logger=JsonlTraceLogger(settings.log_dir / "query_trace.jsonl"),
    )
