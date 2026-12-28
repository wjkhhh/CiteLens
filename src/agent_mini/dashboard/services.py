# 功能：为本地 Dashboard 提供延迟初始化的总览、文档浏览与后续管理操作入口。
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.dashboard.models import OperationResult
from agent_mini.evaluation import evaluate_golden, load_golden_cases
from agent_mini.providers import ProviderConfigError
from agent_mini.providers.factory import (
    create_bm25,
    create_document_manager,
    create_ingestion_pipeline,
    create_manifest_store,
    create_quality_evaluator,
    create_retrieval_pipeline,
    create_vector_store,
)

Factory = Callable[[Settings], Any]
QualityFactory = Callable[[str, Settings], Any]


@dataclass(frozen=True)
class DashboardFactories:
    manifest_store: Factory = create_manifest_store
    vector_store: Factory = create_vector_store
    bm25: Factory = create_bm25
    document_manager: Factory = create_document_manager
    ingestion_pipeline: Factory = create_ingestion_pipeline
    retrieval_pipeline: Factory = create_retrieval_pipeline
    quality_evaluator: QualityFactory = create_quality_evaluator


class DashboardService:
    def __init__(
        self,
        settings: Settings,
        *,
        factories: DashboardFactories | None = None,
    ) -> None:
        self.settings = settings
        self.factories = factories or DashboardFactories()

    def system_overview(self) -> dict[str, Any]:
        manifest_store = self.factories.manifest_store(self.settings)
        vector_store = self.factories.vector_store(self.settings)
        bm25 = self.factories.bm25(self.settings)
        manager = self.factories.document_manager(self.settings)
        manifests = manifest_store.list_all()
        vector_ids = [item for manifest in manifests for item in manifest.vector_store_ids]
        bm25_ids = [item for manifest in manifests for item in manifest.bm25_doc_ids]
        report = manager.reconcile()
        return {
            "providers": {
                "embedding": self.settings.embedding_provider,
                "vector_store": self.settings.vector_store_provider,
                "sparse_store": self.settings.sparse_store_provider,
                "reranker": self.settings.reranker_provider,
                "llm": self.settings.llm_provider,
            },
            "documents": len(manifests),
            "expected_chunks": sum(len(manifest.chunk_ids) for manifest in manifests),
            "present_vector_records": len(vector_store.get_by_ids(vector_ids)),
            "present_bm25_records": len(bm25.get_by_ids(bm25_ids)),
            "consistent": not (
                report.missing_vector_ids
                or report.missing_bm25_ids
                or report.duplicate_source_manifests
            ),
            "reconcile": {
                "missing_vector_ids": report.missing_vector_ids,
                "missing_bm25_ids": report.missing_bm25_ids,
                "duplicate_source_count": len(report.duplicate_source_manifests),
            },
        }

    def list_documents(self, collection: str | None = None) -> list[dict[str, Any]]:
        manifests = self.factories.manifest_store(self.settings).list_all()
        vector_store = self.factories.vector_store(self.settings)
        bm25 = self.factories.bm25(self.settings)
        documents: list[dict[str, Any]] = []
        for manifest in manifests:
            if collection is not None and manifest.collection != collection:
                continue
            payload = manifest.to_dict()
            payload.update(
                {
                    "chunk_count": len(manifest.chunk_ids),
                    "vector_record_count": len(vector_store.get_by_ids(manifest.vector_store_ids)),
                    "bm25_record_count": len(bm25.get_by_ids(manifest.bm25_doc_ids)),
                }
            )
            documents.append(payload)
        return sorted(documents, key=lambda item: str(item["source_path"]))

    def get_document(self, document_id: str) -> OperationResult:
        manifest: IndexManifest | None = self.factories.manifest_store(
            self.settings
        ).get_by_document_id(document_id)
        if manifest is None:
            return OperationResult(status="skip", message="document_not_found")

        vector_records = {
            record.chunk_id: record
            for record in self.factories.vector_store(self.settings).get_by_ids(
                manifest.vector_store_ids
            )
        }
        bm25_records = {
            record.chunk_id: record
            for record in self.factories.bm25(self.settings).get_by_ids(manifest.bm25_doc_ids)
        }
        chunks = [
            _display_chunk(
                chunk_id,
                vector_records.get(chunk_id),
                bm25_records.get(chunk_id),
            )
            for chunk_id in manifest.chunk_ids
        ]
        return OperationResult(
            status="ok",
            message="document_loaded",
            payload={"manifest": manifest.to_dict(), "chunks": chunks},
        )

    def save_upload(self, filename: str, content: bytes, collection: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", collection):
            raise ValueError(
                "collection must start and end with a letter or number and may contain dot, "
                "dash or underscore."
            )
        source_name = Path(filename)
        if source_name.name != filename or source_name.is_absolute():
            raise ValueError("filename must be a local basename.")
        if source_name.suffix.lower() != ".pdf":
            raise ValueError("Only PDF uploads are supported.")
        if not content:
            raise ValueError("Upload content must not be empty.")

        root = (self.settings.data_dir / "uploads" / collection).resolve()
        target = (root / filename).resolve()
        if not target.is_relative_to(root):
            raise ValueError("Upload target is outside the collection directory.")
        root.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".uploading")
        try:
            temporary.write_bytes(content)
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        return target

    def ingest_pdf(
        self,
        path: str | Path,
        collection: str,
        *,
        force: bool = False,
    ) -> OperationResult:
        pdf_path = Path(path)
        if pdf_path.suffix.lower() != ".pdf" or not pdf_path.exists():
            return OperationResult(status="skip", message="pdf_not_found")
        try:
            result = self.factories.ingestion_pipeline(self.settings).run(
                pdf_path, collection=collection, force=force
            )
        except Exception as exc:
            return _safe_error(exc)
        payload = _to_payload(result)
        status = "skip" if payload.get("skipped") else "ok"
        return OperationResult(status=status, message="ingestion_complete", payload=payload)

    def query(self, text: str, collection: str | None, top_k: int) -> OperationResult:
        if not text.strip():
            return OperationResult(status="skip", message="query_required")
        if top_k <= 0:
            return OperationResult(status="skip", message="top_k_must_be_positive")
        try:
            response = self.factories.retrieval_pipeline(self.settings).query(
                text.strip(), collection=collection, top_k=top_k
            )
        except Exception as exc:
            return _safe_error(exc)
        return OperationResult(status="ok", message="query_complete", payload=response.to_dict())

    def reconcile(self, *, repair: bool = False, confirmed: bool = False) -> OperationResult:
        if repair and not confirmed:
            return OperationResult(status="skip", message="confirmation_required")
        try:
            manager = self.factories.document_manager(self.settings)
            result = manager.repair() if repair else manager.reconcile()
        except Exception as exc:
            return _safe_error(exc)
        return OperationResult(
            status="ok",
            message="repair_complete" if repair else "reconcile_complete",
            payload=_to_payload(result),
        )

    def delete_document(
        self,
        source: str,
        collection: str,
        *,
        confirmed: bool = False,
    ) -> OperationResult:
        if not confirmed:
            return OperationResult(status="skip", message="confirmation_required")
        try:
            result = self.factories.document_manager(self.settings).delete_by_source(
                source, collection=collection
            )
        except Exception as exc:
            return _safe_error(exc)
        payload = _to_payload(result)
        if not payload.get("found", False):
            return OperationResult(status="skip", message="document_not_found", payload=payload)
        return OperationResult(status="ok", message="document_deleted", payload=payload)

    def rebuild_document(self, source: str, collection: str) -> OperationResult:
        try:
            result = self.factories.document_manager(self.settings).rebuild_by_source(
                source, collection=collection
            )
        except Exception as exc:
            return _safe_error(exc)
        payload = _to_payload(result)
        status_value = str(payload.get("status", "failed"))
        if status_value in {"not_indexed", "source_missing"}:
            return OperationResult(status="skip", message=status_value, payload=payload)
        if status_value != "rebuilt":
            return OperationResult(
                status="error",
                message="rebuild_failed",
                payload={"status": status_value},
            )
        return OperationResult(status="ok", message="document_rebuilt", payload=payload)

    def recover(self, *, confirmed: bool = False) -> OperationResult:
        if not confirmed:
            return OperationResult(status="skip", message="confirmation_required")
        try:
            recovered = self.factories.document_manager(
                self.settings
            ).recover_pending_transactions()
        except Exception as exc:
            return _safe_error(exc)
        return OperationResult(
            status="ok",
            message="recovery_complete",
            payload={"recovered_count": len(recovered)},
        )

    def run_evaluation(
        self,
        golden_path: str | Path,
        *,
        top_k: int,
        quality_provider: str = "none",
        confirmed_external: bool = False,
        retrieval_mode: str = "standard",
        agentic_max_steps: int = 3,
        include_claim_verification: bool = False,
    ) -> OperationResult:
        path = Path(golden_path).resolve()
        if path.suffix.lower() != ".jsonl" or not path.is_file():
            return OperationResult(status="skip", message="golden_jsonl_not_found")
        if top_k <= 0:
            return OperationResult(status="skip", message="top_k_must_be_positive")
        normalized_provider = quality_provider.strip().lower()
        if normalized_provider not in {"none", "ragas", "deepeval"}:
            return OperationResult(status="skip", message="unsupported_quality_provider")
        if normalized_provider != "none" and not confirmed_external:
            return OperationResult(status="skip", message="confirmation_required")

        quality_evaluator = None
        quality_skip_reason = None
        if normalized_provider != "none":
            try:
                quality_evaluator = self.factories.quality_evaluator(
                    normalized_provider, self.settings
                )
            except ProviderConfigError as exc:
                quality_skip_reason = str(exc)
            except Exception as exc:
                quality_skip_reason = exc.__class__.__name__
        try:
            summary = evaluate_golden(
                pipeline=self.factories.retrieval_pipeline(self.settings),
                cases=load_golden_cases(path),
                top_k=top_k,
                quality_evaluator=quality_evaluator,
                retrieval_mode=retrieval_mode,
                agentic_max_steps=agentic_max_steps,
                manifest_store=self.factories.manifest_store(self.settings),
                include_claim_verification=include_claim_verification,
            )
        except Exception as exc:
            return _safe_error(exc)
        if quality_skip_reason is not None:
            summary["quality"] = {
                "provider": normalized_provider,
                "status": "skip",
                "reason": quality_skip_reason,
            }
        return OperationResult(status="ok", message="evaluation_complete", payload=summary)


def _display_chunk(
    chunk_id: str,
    vector_record: ChunkRecord | None,
    bm25_record: ChunkRecord | None,
) -> dict[str, Any]:
    record = vector_record or bm25_record
    if record is None:
        return {
            "chunk_id": chunk_id,
            "text": None,
            "metadata": {},
            "image_captions": [],
            "storage": "missing",
        }
    metadata = dict(record.metadata)
    return {
        "chunk_id": chunk_id,
        "text": record.text,
        "metadata": metadata,
        "image_captions": list(metadata.get("image_captions", [])),
        "storage": "vector" if vector_record is not None else "bm25",
    }


def _to_payload(value: Any) -> dict[str, Any]:
    if hasattr(value, "to_dict"):
        payload = value.to_dict()
        return dict(payload) if isinstance(payload, dict) else {"value": payload}
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    return {"value": str(value)}


def _safe_error(exc: Exception) -> OperationResult:
    return OperationResult(status="error", message=exc.__class__.__name__)
