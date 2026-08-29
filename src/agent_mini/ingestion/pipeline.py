# 功能：编排 PDF 摄取、跨存储事务补偿和摄取 trace 持久化。
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypeVar

from agent_mini.core.types import Document, IndexManifest, TraceContext
from agent_mini.ingestion.encoding import DenseEncoder
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore, compute_file_sha256
from agent_mini.ingestion.image_captions import build_index_text, captions_for_chunk
from agent_mini.ingestion.loaders.base import BaseLoader
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.ingestion.transaction import (
    CompensationStepResult,
    IndexManifestStore,
    IngestionSnapshot,
    IngestionTransaction,
    IngestionTransactionError,
    safe_exception_summary,
)
from agent_mini.ingestion.wal import IngestionWalEntry, JsonlIngestionWal
from agent_mini.libs.embedding.base import BaseEmbedding
from agent_mini.libs.splitter.base import BaseSplitter
from agent_mini.libs.vector_store.base import BaseVectorStore

T = TypeVar("T")


@dataclass(frozen=True)
class IngestionResult:
    """Summary of one ingestion attempt."""

    source_path: str
    collection: str
    content_hash: str
    skipped: bool = False
    document: Document | None = None
    chunk_ids: list[str] | None = None
    vector_count: int = 0
    bm25_count: int = 0
    trace_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        if self.document is not None:
            payload["document"] = self.document.to_dict()
        payload["chunk_ids"] = self.chunk_ids or []
        return payload


class IngestionRecoveryError(RuntimeError):
    """Raised when a persisted ingestion transaction cannot be restored fully."""


class IngestionPipeline:
    """Runs the MVP ingestion flow for one source file."""

    def __init__(
        self,
        *,
        loader: BaseLoader,
        splitter: BaseSplitter,
        embedding: BaseEmbedding,
        vector_store: BaseVectorStore,
        bm25: BM25Indexer,
        integrity_store: SQLiteFileIntegrityStore,
        manifest_store: IndexManifestStore | None = None,
        trace_logger: JsonlTraceLogger | None = None,
        transaction_wal: JsonlIngestionWal | None = None,
        include_image_captions: bool = False,
        max_caption_chars: int = 500,
    ) -> None:
        self.loader = loader
        self.splitter = splitter
        self.encoder = DenseEncoder(
            embedding,
            include_image_captions=include_image_captions,
            max_caption_chars=max_caption_chars,
        )
        self.include_image_captions = include_image_captions
        self.max_caption_chars = max_caption_chars
        self.vector_store = vector_store
        self.bm25 = bm25
        self.integrity_store = integrity_store
        self.manifest_store = manifest_store
        self.trace_logger = trace_logger
        self.transaction_wal = transaction_wal

    def run(
        self, path: str | Path, *, collection: str = "default", force: bool = False
    ) -> IngestionResult:
        self.recover_pending_transactions()
        source_path = Path(path)
        content_hash = compute_file_sha256(source_path)
        if self.manifest_store is not None:
            existing_manifests = self.manifest_store.list_by_content_hash(content_hash)
            if any(
                manifest.source_path != str(source_path) or manifest.collection != collection
                for manifest in existing_manifests
            ):
                raise ValueError(
                    "Document hash already belongs to a different source or collection."
                )
        trace = TraceContext.start("ingestion")
        transaction: IngestionTransaction | None = None
        wal_transaction_id: str | None = None
        new_manifest: IndexManifest | None = None
        new_ids: list[str] = []

        try:
            if not force and self.integrity_store.should_skip(content_hash):
                trace.record_stage(
                    "skip",
                    method="SQLiteFileIntegrityStore.should_skip",
                    elapsed_ms=0.0,
                    details={"reason": "unchanged", "source_path": str(source_path)},
                )
                result = IngestionResult(
                    source_path=str(source_path),
                    collection=collection,
                    content_hash=content_hash,
                    skipped=True,
                    chunk_ids=[],
                    trace_id=trace.trace_id,
                )
            else:
                if self.manifest_store is not None:
                    snapshot = IngestionSnapshot.capture(
                        source_path=source_path,
                        collection=collection,
                        manifest_store=self.manifest_store,
                        vector_store=self.vector_store,
                        bm25=self.bm25,
                        integrity_store=self.integrity_store,
                    )
                    transaction = IngestionTransaction(
                        snapshot=snapshot,
                        vector_store=self.vector_store,
                        bm25=self.bm25,
                        integrity_store=self.integrity_store,
                        manifest_store=self.manifest_store,
                    )
                    if self.transaction_wal is not None:
                        wal_transaction_id = self.transaction_wal.begin(
                            source_path=str(source_path),
                            collection=collection,
                            content_hash=content_hash,
                            snapshot=snapshot,
                        ).transaction_id
                    self.integrity_store.mark_processing(source_path, file_hash=content_hash)

                document = self._timed(
                    trace,
                    "load",
                    self.loader.__class__.__name__,
                    lambda: self.loader.load(source_path, collection=collection),
                )
                chunks = self._timed(
                    trace,
                    "split",
                    self.splitter.__class__.__name__,
                    lambda: self.splitter.split(document),
                )
                caption_count = sum(len(captions_for_chunk(chunk.metadata)) for chunk in chunks)
                enhanced_chunk_count = sum(
                    build_index_text(
                        chunk,
                        enabled=self.include_image_captions,
                        max_chars=self.max_caption_chars,
                    )
                    != chunk.text
                    for chunk in chunks
                )
                trace.record_stage(
                    "caption_enrichment",
                    method="build_index_text",
                    elapsed_ms=0.0,
                    details={
                        "enabled": self.include_image_captions,
                        "caption_count": caption_count,
                        "enhanced_chunk_count": enhanced_chunk_count,
                    },
                )
                new_ids = [chunk.id for chunk in chunks]
                if transaction is None:
                    snapshot = IngestionSnapshot.capture(
                        source_path=source_path,
                        collection=collection,
                        manifest_store=self.manifest_store,
                        vector_store=self.vector_store,
                        bm25=self.bm25,
                        integrity_store=self.integrity_store,
                        content_hash=content_hash,
                        chunk_ids=new_ids,
                    )
                    transaction = IngestionTransaction(
                        snapshot=snapshot,
                        vector_store=self.vector_store,
                        bm25=self.bm25,
                        integrity_store=self.integrity_store,
                        manifest_store=self.manifest_store,
                    )
                    if self.transaction_wal is not None:
                        wal_transaction_id = self.transaction_wal.begin(
                            source_path=str(source_path),
                            collection=collection,
                            content_hash=content_hash,
                            snapshot=snapshot,
                        ).transaction_id
                    self.integrity_store.mark_processing(source_path, file_hash=content_hash)
                if self.transaction_wal is not None and wal_transaction_id is not None:
                    self.transaction_wal.record_new_ids(wal_transaction_id, new_ids)
                records = self._timed(
                    trace,
                    "embed",
                    self.encoder.__class__.__name__,
                    lambda: self.encoder.encode(chunks),
                )
                vector_count = self._timed(
                    trace,
                    "vector_upsert",
                    self.vector_store.__class__.__name__,
                    lambda: self.vector_store.upsert(records),
                )
                bm25_count = self._timed(
                    trace,
                    "bm25_upsert",
                    self.bm25.__class__.__name__,
                    lambda: self.bm25.upsert(records),
                )
                self.integrity_store.mark_success(
                    source_path,
                    file_hash=content_hash,
                    chunk_count=len(new_ids),
                )
                new_manifest = IndexManifest(
                    document_id=document.id,
                    collection=collection,
                    source_path=str(source_path),
                    content_hash=content_hash,
                    chunk_ids=new_ids,
                    vector_store_ids=new_ids,
                    bm25_doc_ids=new_ids,
                )
                if self.transaction_wal is not None and wal_transaction_id is not None:
                    self.transaction_wal.record_new_manifest(
                        wal_transaction_id, new_manifest.document_id
                    )
                transaction.save_manifest(new_manifest)
                transaction.cleanup_stale(new_manifest)
                if self.transaction_wal is not None and wal_transaction_id is not None:
                    self.transaction_wal.mark_committed(wal_transaction_id)
                result = IngestionResult(
                    source_path=str(source_path),
                    collection=collection,
                    content_hash=content_hash,
                    document=document,
                    chunk_ids=new_ids,
                    vector_count=vector_count,
                    bm25_count=bm25_count,
                    trace_id=trace.trace_id,
                )
        except Exception as exc:
            compensation = (
                transaction.compensate(new_manifest, new_ids, content_hash)
                if transaction is not None
                else []
            )
            has_previous_success = transaction is not None and any(
                record.status == "success" for record in transaction.snapshot.history_records
            )
            if not has_previous_success:
                try:
                    self.integrity_store.mark_failed(
                        source_path,
                        file_hash=content_hash,
                        error_msg=safe_exception_summary(exc),
                    )
                except Exception as history_exc:
                    compensation.append(
                        CompensationStepResult(
                            name="mark_failed_history",
                            succeeded=False,
                            error=safe_exception_summary(history_exc),
                        )
                    )
                else:
                    compensation.append(
                        CompensationStepResult(name="mark_failed_history", succeeded=True)
                    )

            if (
                self.transaction_wal is not None
                and wal_transaction_id is not None
                and all(step.succeeded for step in compensation)
            ):
                self.transaction_wal.mark_recovered(wal_transaction_id)
            if transaction is not None:
                trace.record_stage(
                    "compensation",
                    method=transaction.__class__.__name__,
                    elapsed_ms=0.0,
                    details={
                        "steps": [
                            {"name": step.name, "succeeded": step.succeeded}
                            for step in compensation
                        ]
                    },
                )
            trace.record_stage(
                "error",
                method=exc.__class__.__name__,
                elapsed_ms=0.0,
                details={"source_path": str(source_path)},
                error=safe_exception_summary(exc),
            )
            try:
                self._write_trace(trace)
            except Exception as trace_exc:
                compensation.append(
                    CompensationStepResult(
                        name="write_error_trace",
                        succeeded=False,
                        error=safe_exception_summary(trace_exc),
                    )
                )
            raise IngestionTransactionError(exc, compensation) from exc
        return self._finish(trace, result)

    def recover_pending_transactions(self) -> list[IngestionWalEntry]:
        """Restores every WAL transaction left by an interrupted ingestion process."""

        if self.transaction_wal is None:
            return []
        recovered: list[IngestionWalEntry] = []
        for entry in self.transaction_wal.pending_entries():
            transaction = IngestionTransaction(
                snapshot=entry.snapshot,
                vector_store=self.vector_store,
                bm25=self.bm25,
                integrity_store=self.integrity_store,
                manifest_store=self.manifest_store,
            )
            compensation = transaction.compensate(
                new_manifest=None,
                new_ids=entry.new_ids,
                current_hash=entry.content_hash,
                new_manifest_id=entry.new_manifest_id,
            )
            if not all(step.succeeded for step in compensation):
                raise IngestionRecoveryError(
                    "Persisted ingestion transaction recovery did not complete."
                )
            self.transaction_wal.mark_recovered(entry.transaction_id)
            recovered.append(entry)
        return recovered

    def _timed(self, trace: TraceContext, stage: str, method: str, action: Callable[[], T]) -> T:
        started = time.perf_counter()
        result = action()
        elapsed_ms = (time.perf_counter() - started) * 1000
        trace.record_stage(stage, method=method, elapsed_ms=elapsed_ms, details=_summarize(result))
        return result

    def _finish(self, trace: TraceContext, result: IngestionResult) -> IngestionResult:
        trace.finish()
        self._write_trace(trace)
        return result

    def _write_trace(self, trace: TraceContext) -> None:
        if self.trace_logger is not None:
            self.trace_logger.write(trace)


def _summarize(value: object) -> dict[str, object]:
    if isinstance(value, list):
        return {"count": len(value)}
    if isinstance(value, Document):
        details: dict[str, object] = {
            "document_id": value.id,
            "text_length": len(value.text),
        }
        for key in ("parser", "fallback_used", "pdf_quality"):
            if key in value.metadata:
                details[key] = value.metadata[key]
        caption_report = _normalize_image_caption_report(value.metadata.get("image_caption_report"))
        if caption_report is not None:
            details["image_caption_report"] = caption_report
        return details
    if isinstance(value, int):
        return {"count": value}
    return {}


_IMAGE_CAPTION_REPORT_COUNTERS = (
    "discovered",
    "eligible",
    "unique_requests",
    "succeeded",
    "failed",
    "skipped",
)
_IMAGE_CAPTION_REASON_CODES = frozenset(
    {
        "extractor_error",
        "http_error",
        "invalid_response",
        "limit_reached",
        "network_error",
        "provider_error",
        "timeout",
        "too_large",
        "too_small",
        "unsupported_format",
    }
)


def _normalize_image_caption_report(value: object) -> dict[str, object] | None:
    try:
        if not isinstance(value, Mapping):
            return None
        enabled = value.get("enabled")
        counters = {key: value.get(key) for key in _IMAGE_CAPTION_REPORT_COUNTERS}
        reasons = value.get("reasons")
        if not isinstance(reasons, Mapping):
            return None
        reason_items = tuple(reasons.items())

        if type(enabled) is not bool:
            return None
        if any(type(counter) is not int or counter < 0 for counter in counters.values()):
            return None

        normalized_reasons: dict[str, int] = {}
        for reason, count in reason_items:
            if (
                type(reason) is str
                and reason in _IMAGE_CAPTION_REASON_CODES
                and type(count) is int
                and count >= 0
            ):
                normalized_reasons[reason] = count
        return {
            "enabled": enabled,
            **counters,
            "reasons": normalized_reasons,
        }
    except Exception:
        return None
