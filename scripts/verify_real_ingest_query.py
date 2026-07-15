# 功能：按需验证真实 embedding + Qdrant 的摄取、查询、漂移修复、trace 与清理闭环。
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from agent_mini.config import Settings
from agent_mini.core.types import Document
from agent_mini.ingestion.document_manager import DocumentManager, ReconcileReport
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.base import BaseLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.providers import create_bm25, create_embedding, create_llm, create_vector_store
from agent_mini.retrieval.pipeline import RetrievalPipeline

REAL_EMBEDDING_PROVIDERS = {"dashscope", "openai_compatible", "openai-compatible"}
DEFAULT_TEXT = (
    "agent-mini real ingest query validation writes a temporary document, "
    "embeds it with the configured real embedding provider, stores vectors in Qdrant, "
    "retrieves the matching chunk, returns citations, and records trace files."
)
DEFAULT_QUERY = "What does agent-mini real ingest query validation check?"


@dataclass(frozen=True)
class RealIngestQueryResult:
    collection: str
    source_path: str
    chunk_count: int
    vector_count: int
    bm25_count: int
    result_count: int
    citation_count: int
    answerable: bool
    answer_generated: bool
    ingestion_trace_exists: bool
    query_trace_exists: bool
    repair_before_missing_vector_ids: dict[str, list[str]]
    repair_after_consistent: bool
    repair_result_statuses: list[str]
    second_result_count: int
    cleanup_deleted: int


class VerificationCleanupError(RuntimeError):
    """Raised when validation cleanup fails without exposing provider details."""


class SyntheticLoader(BaseLoader):
    """Loads deterministic text while the rest of the pipeline uses production components."""

    def __init__(self, text: str, run_token: str | None = None) -> None:
        self.text = text
        self.run_token = run_token or uuid4().hex

    def load(self, path: str | Path, *, collection: str = "default") -> Document:
        source_path = str(path)
        return Document(
            id=f"synthetic:{self.run_token}:{Path(path).name}",
            source=source_path,
            text=self.text,
            metadata={
                "source": source_path,
                "source_path": source_path,
                "doc_type": "synthetic",
                "page": 1,
            },
            collection=collection,
            parser_version="synthetic-real-ingest-query-v1",
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify optional real ingest/query flow.")
    parser.add_argument("--env-file", default=None, help="Optional .env file to load first.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--collection",
        default=None,
        help="Logical metadata collection for the temporary validation document.",
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Query used for retrieval.")
    parser.add_argument("--text", default=DEFAULT_TEXT, help="Synthetic document text.")
    parser.add_argument(
        "--keep-vectors",
        action="store_true",
        help="Keep written vectors instead of deleting this validation run.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.env_file:
        _load_env_file(Path(args.env_file))
    settings = Settings.load(args.settings)

    skip_reason = _skip_reason(settings)
    if skip_reason:
        _skip("Real ingest/query", skip_reason)
        return 0

    try:
        result = verify_ingest_query(
            settings,
            collection=args.collection,
            query=args.query,
            text=args.text,
            cleanup=not args.keep_vectors,
        )
    except Exception as exc:
        _fail("Real ingest/query", exc)
        return 1

    _pass(
        "Real ingest/query",
        (
            f"collection={result.collection!r} chunks={result.chunk_count} "
            f"vectors={result.vector_count} citations={result.citation_count} "
            f"answerable={result.answerable} answer_generated={result.answer_generated}"
        ),
    )
    _pass(
        "Repair",
        (
            "before_missing_vector_ids="
            f"{result.repair_before_missing_vector_ids} "
            f"after_consistent={result.repair_after_consistent} "
            f"statuses={result.repair_result_statuses}"
        ),
    )
    _pass("Second retrieval", f"returned {result.second_result_count} result(s) after repair")
    _pass(
        "Trace",
        (f"ingestion={result.ingestion_trace_exists} query={result.query_trace_exists}"),
    )
    if args.keep_vectors:
        _pass("Cleanup", "kept vectors by request")
    else:
        _pass("Cleanup", f"deleted {result.cleanup_deleted} vector(s)")
    return 0


def verify_ingest_query(
    settings: Settings,
    *,
    collection: str | None = None,
    query: str = DEFAULT_QUERY,
    text: str = DEFAULT_TEXT,
    cleanup: bool = True,
    run_id: str | None = None,
) -> RealIngestQueryResult:
    collection_name = collection or f"agent-mini-real-ingest-query-{uuid4().hex[:10]}"
    run_token = run_id or uuid4().hex
    with tempfile.TemporaryDirectory(
        prefix="agent-mini-real-ingest-query-",
        ignore_cleanup_errors=True,
    ) as temp_root:
        temp_dir = Path(temp_root)
        source_path = temp_dir / "real-ingest-query-smoke.txt"
        source_path.write_text(text, encoding="utf-8")

        local_settings = replace(
            settings,
            data_dir=temp_dir / "data",
            log_dir=temp_dir / "logs",
        )
        local_settings.data_dir.mkdir(parents=True, exist_ok=True)
        local_settings.log_dir.mkdir(parents=True, exist_ok=True)

        embedding = create_embedding(local_settings)
        vector_store = create_vector_store(local_settings)
        if hasattr(vector_store, "ensure_collection"):
            vector_store.ensure_collection()
        bm25 = create_bm25(local_settings)
        integrity_store = SQLiteFileIntegrityStore(
            local_settings.data_dir / "ingestion_history.sqlite3"
        )
        manifest_store = JsonIndexManifestStore(
            local_settings.data_dir / "db" / "manifests" / "index.json"
        )

        ingestion_trace = local_settings.log_dir / "ingestion_trace.jsonl"
        query_trace = local_settings.log_dir / "query_trace.jsonl"
        ingestion = IngestionPipeline(
            loader=SyntheticLoader(text, run_token=run_token),
            splitter=RecursiveSplitter(),
            embedding=embedding,
            vector_store=vector_store,
            bm25=bm25,
            integrity_store=integrity_store,
            manifest_store=manifest_store,
            trace_logger=JsonlTraceLogger(ingestion_trace),
        )
        manager = DocumentManager(
            vector_store=vector_store,
            bm25=bm25,
            integrity_store=integrity_store,
            manifest_store=manifest_store,
            ingestion_pipeline=ingestion,
        )
        llm = create_llm(local_settings) if local_settings.llm_answer_enabled else None
        retrieval = RetrievalPipeline(
            embedding=embedding,
            vector_store=vector_store,
            bm25=bm25,
            min_score=0.0,
            min_sources=1,
            citation_required=True,
            trace_logger=JsonlTraceLogger(query_trace),
            llm=llm,
            enable_answer_synthesis=local_settings.llm_answer_enabled,
        )

        ingestion_result = None
        chunk_ids: list[str] = []
        cleanup_deleted = 0
        try:
            ingestion_result = ingestion.run(source_path, collection=collection_name)
            chunk_ids = ingestion_result.chunk_ids or []
            if not chunk_ids:
                raise RuntimeError("Ingestion returned no chunk IDs for drift validation.")

            response = retrieval.query(query, top_k=3, collection=collection_name)
            if not response.results:
                raise RuntimeError("Retrieval returned no results for the validation document.")
            if not response.citations:
                raise RuntimeError("Retrieval returned no citations for the validation document.")

            drift_vector_id = chunk_ids[0]
            drift_deleted = vector_store.delete_by_ids([drift_vector_id])
            if drift_deleted != 1:
                raise RuntimeError(
                    "Exact drift deletion did not remove one vector: "
                    f"{drift_deleted} for {drift_vector_id!r}."
                )

            reconcile_before = manager.reconcile()
            if drift_vector_id not in _reported_missing_vector_ids(reconcile_before):
                raise RuntimeError(
                    f"Reconcile did not report deleted vector ID {drift_vector_id!r}."
                )

            repair_report = manager.repair()
            if drift_vector_id not in _reported_missing_vector_ids(repair_report.before):
                raise RuntimeError(f"Repair before-report omitted vector ID {drift_vector_id!r}.")
            repair_after_consistent = _reconcile_consistent(repair_report.after)
            if not repair_after_consistent:
                raise RuntimeError("Repair after-report remains inconsistent.")
            repair_result_statuses = [item.status for item in repair_report.results]
            if not repair_result_statuses or any(
                status != "rebuilt" for status in repair_result_statuses
            ):
                raise RuntimeError(
                    f"Repair returned unresolved rebuild statuses: {repair_result_statuses}."
                )

            second_response = retrieval.query(query, top_k=3, collection=collection_name)
            if not second_response.results:
                raise RuntimeError("Retrieval returned no results after repairing vector drift.")
        finally:
            primary_exception = sys.exc_info()[1]
            if cleanup:
                try:
                    cleanup_deleted = vector_store.delete_by_metadata(
                        {"collection": collection_name, "source": str(source_path)}
                    )
                    if primary_exception is None and ingestion_result is not None:
                        if cleanup_deleted < ingestion_result.vector_count:
                            raise RuntimeError(
                                "Cleanup deleted fewer vectors than this validation run wrote: "
                                f"{cleanup_deleted} < {ingestion_result.vector_count}."
                            )
                        remaining = vector_store.get_by_ids(chunk_ids)
                        if remaining:
                            raise RuntimeError(
                                "Cleanup left validation vector IDs: "
                                f"{[record.chunk_id for record in remaining]}"
                            )
                except Exception as cleanup_exc:
                    cleanup_error = VerificationCleanupError(
                        f"Validation cleanup failed: {type(cleanup_exc).__name__}"
                    )
                    if primary_exception is not None:
                        primary_exception.add_note(str(cleanup_error))
                    else:
                        raise cleanup_error from cleanup_exc
        return RealIngestQueryResult(
            collection=collection_name,
            source_path=str(source_path),
            chunk_count=len(chunk_ids),
            vector_count=ingestion_result.vector_count,
            bm25_count=ingestion_result.bm25_count,
            result_count=len(response.results),
            citation_count=len(response.citations),
            answerable=response.answerable,
            answer_generated=bool(response.answer),
            ingestion_trace_exists=ingestion_trace.exists(),
            query_trace_exists=query_trace.exists(),
            repair_before_missing_vector_ids=reconcile_before.missing_vector_ids,
            repair_after_consistent=repair_after_consistent,
            repair_result_statuses=repair_result_statuses,
            second_result_count=len(second_response.results),
            cleanup_deleted=cleanup_deleted,
        )


def _reported_missing_vector_ids(report: ReconcileReport) -> set[str]:
    return {chunk_id for chunk_ids in report.missing_vector_ids.values() for chunk_id in chunk_ids}


def _reconcile_consistent(report: ReconcileReport) -> bool:
    return not (
        report.missing_vector_ids or report.missing_bm25_ids or report.duplicate_source_manifests
    )


def _skip_reason(settings: Settings) -> str | None:
    if settings.embedding_provider.lower() not in REAL_EMBEDDING_PROVIDERS:
        return f"embedding provider is {settings.embedding_provider!r}"
    if settings.vector_store_provider.lower() != "qdrant":
        return f"vector store provider is {settings.vector_store_provider!r}"
    return None


def _load_env_file(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ[key.strip()] = value.strip().strip('"').strip("'")


def _pass(name: str, detail: str) -> None:
    print(f"PASS: {name} - {detail}")


def _skip(name: str, reason: str) -> None:
    print(f"SKIP: {name} - {reason}")


def _fail(name: str, exc: Exception) -> None:
    print(f"FAIL: {name} - {exc.__class__.__name__}: {exc}")
    for note in getattr(exc, "__notes__", []):
        if note.startswith("Validation cleanup failed: "):
            print(f"FAIL: Cleanup - {note}")


if __name__ == "__main__":
    raise SystemExit(main())
