# 功能：使用真实 PDF、embedding 与 Qdrant 验证生产摄取、检索、引用和向量清理链路。
from __future__ import annotations

import argparse
import importlib.util
import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from agent_mini.config import Settings
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.providers import create_bm25, create_embedding, create_vector_store
from agent_mini.retrieval.pipeline import RetrievalPipeline

_REAL_EMBEDDING_PROVIDERS = {"dashscope", "openai_compatible", "openai-compatible"}
_PDF_TEXT = "agent-mini real PDF service validation confirms citations from Qdrant."
_QUERY = "What does the real PDF service validation confirm?"


@dataclass(frozen=True)
class RealPdfIngestQueryResult:
    parser: str
    page_count: int
    chunk_count: int
    citation_count: int
    cleanup_deleted: int


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify real PDF ingest/query with real providers."
    )
    parser.add_argument("--env-file", default=None, help="Optional .env file to load first.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument("--collection", default=None, help="Temporary logical collection.")
    return parser


def verify_real_pdf_ingest_query(
    settings: Settings, *, collection: str | None = None
) -> RealPdfIngestQueryResult:
    import pymupdf

    collection_name = collection or f"agent-mini-real-pdf-{uuid4().hex[:10]}"
    with tempfile.TemporaryDirectory(
        prefix="agent-mini-real-pdf-", ignore_cleanup_errors=True
    ) as root:
        root_path = Path(root)
        pdf_path = root_path / "real-provider-validation.pdf"
        with pymupdf.open() as document:
            for text in (_PDF_TEXT, "Second page preserves PDF page metadata."):
                page = document.new_page()
                page.insert_text((72, 72), text)
            document.save(str(pdf_path))

        local_settings = replace(
            settings,
            data_dir=root_path / "data",
            log_dir=root_path / "logs",
        )
        local_settings.data_dir.mkdir(parents=True, exist_ok=True)
        local_settings.log_dir.mkdir(parents=True, exist_ok=True)
        vector_store = create_vector_store(local_settings)
        if hasattr(vector_store, "ensure_collection"):
            vector_store.ensure_collection()
        bm25 = create_bm25(local_settings)
        pipeline = IngestionPipeline(
            loader=PdfLoader(),
            splitter=RecursiveSplitter(),
            embedding=create_embedding(local_settings),
            vector_store=vector_store,
            bm25=bm25,
            integrity_store=SQLiteFileIntegrityStore(
                local_settings.data_dir / "ingestion_history.sqlite3"
            ),
            manifest_store=JsonIndexManifestStore(
                local_settings.data_dir / "db" / "manifests" / "index.json"
            ),
            trace_logger=JsonlTraceLogger(local_settings.log_dir / "ingestion_trace.jsonl"),
        )
        retrieval = RetrievalPipeline(
            embedding=create_embedding(local_settings),
            vector_store=vector_store,
            bm25=bm25,
            min_score=0.0,
            min_sources=1,
            citation_required=True,
        )
        result = pipeline.run(pdf_path, collection=collection_name)
        response = retrieval.query(_QUERY, top_k=3, collection=collection_name)
        chunk_ids = result.chunk_ids or []
        cleanup_deleted = 0
        try:
            if result.document is None or result.document.metadata.get("page_count") != 2:
                raise RuntimeError("PDF loader did not preserve two pages.")
            if not response.results or not response.citations:
                raise RuntimeError("PDF retrieval did not return results and citations.")
            return RealPdfIngestQueryResult(
                parser=str(result.document.metadata.get("parser")),
                page_count=int(result.document.metadata["page_count"]),
                chunk_count=len(chunk_ids),
                citation_count=len(response.citations),
                cleanup_deleted=0,
            )
        finally:
            cleanup_deleted = vector_store.delete_by_metadata(
                {"collection": collection_name, "source": str(pdf_path)}
            )
            if cleanup_deleted < result.vector_count:
                raise RuntimeError(
                    "PDF validation cleanup removed fewer vectors than were written."
                )


def _load_env_file(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        os.environ[key.strip()] = value.strip().strip('"').strip("'")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if importlib.util.find_spec("pymupdf") is None:
        print("SKIP: Real PDF ingest/query requires pymupdf; install agent-mini[pdf].")
        return 0
    if args.env_file:
        _load_env_file(Path(args.env_file))
    settings = Settings.load(args.settings)
    if settings.embedding_provider.lower() not in _REAL_EMBEDDING_PROVIDERS:
        print(
            f"SKIP: Real PDF ingest/query - embedding provider is {settings.embedding_provider!r}"
        )
        return 0
    if settings.vector_store_provider.lower() != "qdrant":
        print(f"SKIP: Real PDF ingest/query - vector store is {settings.vector_store_provider!r}")
        return 0
    try:
        result = verify_real_pdf_ingest_query(settings, collection=args.collection)
    except Exception as exc:
        print(f"FAIL: Real PDF ingest/query - {type(exc).__name__}: {exc}")
        return 1
    print(
        "PASS: Real PDF ingest/query - "
        f"parser={result.parser!r} pages={result.page_count} chunks={result.chunk_count} "
        f"citations={result.citation_count} cleanup=completed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
