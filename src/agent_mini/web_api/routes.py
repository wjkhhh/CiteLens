# 功能：实现 FastAPI REST/SSE 路由，委托 DashboardService、TraceReader 与 McpServer 处理请求。
from __future__ import annotations

import importlib.util
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from agent_mini.config import Settings
from agent_mini.dashboard.services import DashboardService
from agent_mini.dashboard.trace_reader import read_trace_jsonl
from agent_mini.ingestion.wal import IngestionWalError, JsonlIngestionWal
from agent_mini.libs.reranker.cross_encoder import (
    CrossEncoderReranker,
    resolve_local_cross_encoder_source,
)
from agent_mini.mcp.server import McpServer
from agent_mini.providers.factory import (
    create_bm25,
    create_manifest_store,
    create_retrieval_pipeline,
    create_vector_store,
)
from agent_mini.web_api.schemas import (
    DeleteDocumentRequest,
    DemoReadOnlyError,
    EvaluationRunRequest,
    IngestRequest,
    McpRpcResponse,
    QueryRequest,
    RebuildDocumentRequest,
    ReconcileRequest,
    RecoverRequest,
)
from agent_mini.web_api.streaming import enrich_retrieval_payload, stream_query_events

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
PDF_MAGIC = b"%PDF-"
REPO_ROOT = Path(__file__).resolve().parents[3]
_DOC_LIST_CACHE_MAX = 16
_DOC_DETAIL_CACHE_MAX = 16
_WAL_STATS_CACHE_MAX = 8
_RERANKER_PROBE_TTL_SECONDS = 60.0
_WAL_STATS_CACHE: OrderedDict[tuple[str, int, int], dict[str, Any]] = OrderedDict()
_WAL_STATS_CACHE_LOCK = threading.Lock()


def build_api_router(
    service: DashboardService,
    *,
    demo_readonly: bool,
    reranker_capability_probe: Callable[[Settings], dict[str, Any]] | None = None,
    cross_encoder_factory: Callable[[str, int], CrossEncoderReranker] | None = None,
) -> APIRouter:
    """Create the /api router bound to a DashboardService and read-only guard."""
    router = APIRouter(prefix="/api")
    custom_capability_probe = reranker_capability_probe is not None
    capability_probe = reranker_capability_probe or _probe_local_reranker_capability
    reranker_cache: dict[tuple[str, int], CrossEncoderReranker] = {}
    reranker_cache_lock = threading.Lock()
    reranker_probe_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    can_cache_local_reads = _can_use_local_read_cache(service)
    read_cache_lock = threading.Lock()
    cache_epoch = 0
    overview_cache: tuple[tuple[Any, ...], dict[str, Any]] | None = None
    documents_cache: OrderedDict[tuple[Any, ...], list[dict[str, Any]]] = OrderedDict()
    document_detail_cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()

    def invalidate_read_cache() -> None:
        nonlocal cache_epoch, overview_cache
        with read_cache_lock:
            cache_epoch += 1
            overview_cache = None
            documents_cache.clear()
            document_detail_cache.clear()

    def get_cached_cross_encoder(model_name: str, max_length: int) -> CrossEncoderReranker:
        cache_key = (model_name, max_length)
        with reranker_cache_lock:
            cached = reranker_cache.get(cache_key)
            if cached is None:
                builder = cross_encoder_factory or (
                    lambda m, ml: CrossEncoderReranker(model_name=m, max_length=ml)
                )
                cached = builder(model_name, max_length)
                reranker_cache[cache_key] = cached
            return cached

    def current_reranker_capability(target_settings: Settings) -> dict[str, Any]:
        if custom_capability_probe:
            info = dict(capability_probe(target_settings))
        else:
            now = time.monotonic()
            model_key = target_settings.reranker_model
            with reranker_cache_lock:
                probe_entry = reranker_probe_cache.get(model_key)
            if probe_entry is not None and now - probe_entry[0] < _RERANKER_PROBE_TTL_SECONDS:
                info = dict(probe_entry[1])
            else:
                probed = dict(capability_probe(target_settings))
                with reranker_cache_lock:
                    reranker_probe_cache[model_key] = (now, dict(probed))
                info = probed
        cache_key = (target_settings.reranker_model, target_settings.reranker_max_length)
        with reranker_cache_lock:
            cached = reranker_cache.get(cache_key)
        info["warmed_up"] = bool(cached is not None and cached.warmup_state == "ready")
        return info

    def require_writable() -> None:
        if demo_readonly:
            raise DemoReadOnlyError()

    def build_mcp_server() -> McpServer:
        def get_doc_payload(document_id: str) -> dict[str, Any] | None:
            res = service.get_document(document_id)
            return res.payload if res.status == "ok" else None

        return McpServer(
            pipeline_factory=lambda: service.factories.retrieval_pipeline(service.settings),
            default_top_k=service.settings.retrieval_top_k,
            default_collection=service.settings.default_collection,
            list_documents_fn=service.list_documents,
            get_document_fn=get_doc_payload,
        )

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "project": service.settings.project_name,
            "demo_readonly": demo_readonly,
        }

    @router.get("/overview")
    def overview() -> dict[str, Any]:
        nonlocal overview_cache
        cache_key: tuple[Any, ...] | None = None
        if can_cache_local_reads:
            fingerprint = _storage_fingerprint(service.settings)
            with read_cache_lock:
                cache_key = (cache_epoch, fingerprint)
                if overview_cache is not None and overview_cache[0] == cache_key:
                    return dict(overview_cache[1])

        summary = service.system_overview()
        manifests = service.factories.manifest_store(service.settings).list_all()
        collections = sorted(
            {service.settings.default_collection, *(manifest.collection for manifest in manifests)}
        )
        sqlite_stats = _read_sqlite_stats(service.settings.data_dir / "ingestion_history.sqlite3")
        wal_stats = _read_wal_stats(service.settings.data_dir / "db" / "ingestion.wal.jsonl")
        summary.update(
            {
                "project": service.settings.project_name,
                "demo_readonly": demo_readonly,
                "default_collection": service.settings.default_collection,
                "collections": collections,
                "pdf_parser": service.settings.pdf_parser,
                "llm_answer_enabled": service.settings.llm_answer_enabled,
                "vision_enabled": service.settings.vision_enabled,
                "image_captions_in_retrieval": service.settings.image_captions_include_in_retrieval,
                "retrieval": {
                    "top_k": service.settings.retrieval_top_k,
                    "candidate_multiplier": service.settings.retrieval_candidate_multiplier,
                    "rrf_rank_constant": service.settings.retrieval_rrf_rank_constant,
                    "dense_weight": service.settings.retrieval_dense_weight,
                    "sparse_weight": service.settings.retrieval_sparse_weight,
                    "query_expansion_profile": service.settings.retrieval_query_expansion_profile,
                    "candidate_selection_profile": (
                        service.settings.retrieval_candidate_selection_profile
                    ),
                },
                "reranker": {
                    "provider": service.settings.reranker_provider,
                    "model": service.settings.reranker_model,
                    "top_m": service.settings.reranker_top_m,
                    "fusion_rank_weight": service.settings.reranker_fusion_rank_weight,
                },
                "no_answer": {
                    "min_score": service.settings.no_answer_min_score,
                    "min_rerank_score": service.settings.no_answer_min_rerank_score,
                    "min_sources": service.settings.no_answer_min_sources,
                    "citation_required": service.settings.citation_required,
                },
                "sqlite": sqlite_stats,
                "wal": wal_stats,
            }
        )
        if cache_key is not None:
            with read_cache_lock:
                if cache_key[0] == cache_epoch:
                    overview_cache = (cache_key, dict(summary))
        return summary

    @router.get("/documents")
    def list_documents(collection: Annotated[str | None, Query()] = None) -> dict[str, Any]:
        normalized_collection = collection or ""
        cache_key: tuple[Any, ...] | None = None
        if can_cache_local_reads:
            fingerprint = _storage_fingerprint(service.settings)
            with read_cache_lock:
                cache_key = (cache_epoch, normalized_collection, fingerprint)
                cached_docs = documents_cache.get(cache_key)
                if cached_docs is not None:
                    documents_cache.move_to_end(cache_key)
                    refreshed = [
                        {
                            **item,
                            "pdf_available": (
                                _is_valid_pdf_file(Path(str(item.get("source_path", ""))))
                                if item.get("source_path")
                                else False
                            ),
                        }
                        for item in cached_docs
                    ]
                    return {
                        "documents": refreshed,
                        "total": len(refreshed),
                        "demo_readonly": demo_readonly,
                    }

        docs = service.list_documents(collection=collection or None)
        vector_store = service.factories.vector_store(service.settings)
        bm25 = service.factories.bm25(service.settings)
        enriched: list[dict[str, Any]] = []
        for doc in docs:
            item = dict(doc)
            source_path = str(item.get("source_path", ""))
            item["source_name"] = Path(source_path).name if source_path else "unknown"
            item["pdf_available"] = _is_valid_pdf_file(Path(source_path)) if source_path else False
            first_ids = list(item.get("chunk_ids", []))[:1]
            parser_meta = _extract_parser_meta(first_ids, vector_store, bm25)
            item["parser_meta"] = parser_meta
            enriched.append(item)
        if cache_key is not None:
            with read_cache_lock:
                if cache_key[0] == cache_epoch:
                    documents_cache[cache_key] = [dict(item) for item in enriched]
                    documents_cache.move_to_end(cache_key)
                    while len(documents_cache) > _DOC_LIST_CACHE_MAX:
                        documents_cache.popitem(last=False)
        return {
            "documents": enriched,
            "total": len(enriched),
            "demo_readonly": demo_readonly,
        }

    @router.get("/documents/{document_id}")
    def get_document(document_id: str) -> dict[str, Any]:
        cache_key: tuple[Any, ...] | None = None
        if can_cache_local_reads:
            fingerprint = _storage_fingerprint(service.settings)
            with read_cache_lock:
                cache_key = (cache_epoch, document_id, fingerprint)
                cached_detail = document_detail_cache.get(cache_key)
                if cached_detail is not None:
                    document_detail_cache.move_to_end(cache_key)
                    cached_payload = cached_detail["payload"]
                    manifest = cached_payload.get("manifest", {})
                    source_path = str(manifest.get("source_path", ""))
                    live_pdf_available = (
                        _is_valid_pdf_file(Path(source_path)) if source_path else False
                    )
                    return {
                        **cached_detail,
                        "payload": {
                            **cached_payload,
                            "pdf_available": live_pdf_available,
                        },
                    }

        result = service.get_document(document_id)
        if result.status == "skip" and result.message == "document_not_found":
            raise HTTPException(status_code=404, detail="Document not found.")
        payload = dict(result.payload)
        manifest = payload.get("manifest", {})
        source_path = str(manifest.get("source_path", ""))
        chunks = payload.get("chunks", [])
        parser_meta = _parser_meta_from_chunks(chunks)
        payload["source_name"] = Path(source_path).name if source_path else "unknown"
        payload["pdf_available"] = _is_valid_pdf_file(Path(source_path)) if source_path else False
        payload["parser_meta"] = parser_meta
        response = {
            "status": result.status,
            "message": result.message,
            "payload": payload,
        }
        if cache_key is not None:
            with read_cache_lock:
                if cache_key[0] == cache_epoch:
                    document_detail_cache[cache_key] = response
                    document_detail_cache.move_to_end(cache_key)
                    while len(document_detail_cache) > _DOC_DETAIL_CACHE_MAX:
                        document_detail_cache.popitem(last=False)
        return response

    @router.get("/documents/{document_id}/pdf")
    def get_document_pdf(document_id: str) -> FileResponse:
        manifest = service.factories.manifest_store(service.settings).get_by_document_id(
            document_id
        )
        if manifest is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        source_path = manifest.source_path
        if not source_path or "\x00" in source_path:
            raise HTTPException(status_code=404, detail="PDF file is unavailable.")
        pdf_path = Path(source_path).resolve(strict=False)
        if not _is_valid_pdf_file(pdf_path):
            raise HTTPException(status_code=404, detail="PDF file is unavailable.")
        ascii_name = (
            pdf_path.name.encode("ascii", "ignore").decode("ascii").strip() or "document.pdf"
        )
        if not ascii_name.lower().endswith(".pdf"):
            ascii_name = f"{ascii_name}.pdf"
        encoded_name = quote(pdf_path.name, safe="")
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            headers={
                "Content-Disposition": (
                    f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}"
                ),
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/documents/upload")
    async def upload_document(
        file: Annotated[UploadFile, File(...)],
        collection: Annotated[str, Form()] = "default",
        auto_ingest: Annotated[bool, Form()] = True,
        force: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        require_writable()
        filename = Path(file.filename or "").name
        if not filename or filename != (file.filename or ""):
            raise HTTPException(status_code=400, detail="filename must be a local basename.")
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded PDF exceeds 50 MiB limit.")
        if not content.startswith(PDF_MAGIC):
            raise HTTPException(status_code=400, detail="Uploaded file must be a valid PDF.")
        try:
            saved_path = service.save_upload(filename, content, collection)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

        ingestion_result = None
        if auto_ingest:
            ingestion_result = service.ingest_pdf(
                saved_path,
                collection=collection,
                force=force,
            ).to_dict()
            invalidate_read_cache()
        return {
            "status": "ok",
            "message": "upload_complete",
            "payload": {
                "filename": saved_path.name,
                "saved_path": str(saved_path),
                "collection": collection,
                "size_bytes": len(content),
                "ingestion": ingestion_result,
            },
        }

    @router.post("/documents/ingest")
    def ingest_document(request: IngestRequest) -> dict[str, Any]:
        require_writable()
        result = service.ingest_pdf(
            request.source_path,
            collection=request.collection,
            force=request.force,
        )
        invalidate_read_cache()
        return result.to_dict()

    @router.delete("/documents")
    def delete_document(request: DeleteDocumentRequest) -> dict[str, Any]:
        require_writable()
        payload = service.delete_document(
            request.source,
            request.collection,
            confirmed=request.confirmed,
        ).to_dict()
        invalidate_read_cache()
        return payload

    @router.post("/documents/rebuild")
    def rebuild_document(request: RebuildDocumentRequest) -> dict[str, Any]:
        require_writable()
        payload = service.rebuild_document(request.source, request.collection).to_dict()
        invalidate_read_cache()
        return payload

    @router.post("/maintenance/reconcile")
    def reconcile(request: ReconcileRequest) -> dict[str, Any]:
        if request.repair:
            require_writable()
        result = service.reconcile(repair=request.repair, confirmed=request.confirmed)
        if request.repair:
            invalidate_read_cache()
        payload = result.to_dict()
        payload["sqlite"] = _read_sqlite_stats(
            service.settings.data_dir / "ingestion_history.sqlite3"
        )
        payload["wal"] = _read_wal_stats(service.settings.data_dir / "db" / "ingestion.wal.jsonl")
        return payload

    @router.post("/maintenance/recover")
    def recover(request: RecoverRequest) -> dict[str, Any]:
        require_writable()
        result = service.recover(confirmed=request.confirmed)
        invalidate_read_cache()
        payload = result.to_dict()
        payload["wal"] = _read_wal_stats(service.settings.data_dir / "db" / "ingestion.wal.jsonl")
        return payload

    @router.post("/query")
    def query_sync(request: QueryRequest) -> dict[str, Any]:
        if request.mode == "agentic":
            from agent_mini.retrieval.agentic import AgenticRetrievalOrchestrator

            pipeline = service.factories.retrieval_pipeline(service.settings)
            manifests = service.factories.manifest_store(service.settings).list_all()
            orchestrator = AgenticRetrievalOrchestrator(
                pipeline=pipeline,
                manifests=manifests,
                max_steps=request.max_steps,
            )
            agentic_res = orchestrator.run(
                request.query.strip(),
                top_k=request.top_k,
                collection=request.collection or None,
                max_steps=request.max_steps,
                include_extractive_summary=True,
                verify_claims=True,
            )
            enriched = enrich_retrieval_payload(
                agentic_res.response.to_dict(),
                manifests,
                collection=request.collection or None,
            )
            enriched["mode"] = "agentic"
            enriched["answer_source"] = agentic_res.answer_source
            enriched["agent_steps"] = [step.to_dict() for step in agentic_res.steps]
            enriched["sub_queries"] = list(agentic_res.sub_queries)
            enriched["planner"] = agentic_res.planner
            enriched["verification"] = (
                agentic_res.verification.to_dict() if agentic_res.verification else None
            )
            return {
                "status": "ok",
                "message": "query_complete",
                "payload": enriched,
            }

        result = service.query(request.query, request.collection or None, request.top_k)
        data = result.to_dict()
        if result.status == "ok":
            manifests = service.factories.manifest_store(service.settings).list_all()
            data["payload"] = enrich_retrieval_payload(
                data["payload"],
                manifests,
                collection=request.collection or None,
            )
        return data

    @router.post("/query/stream")
    async def query_stream(request: QueryRequest) -> StreamingResponse:
        if not request.query.strip():
            raise HTTPException(status_code=400, detail="query must be non-empty.")
        generator = stream_query_events(
            service,
            query=request.query,
            top_k=request.top_k,
            collection=request.collection or None,
            mode=request.mode,
            max_steps=request.max_steps,
            verify_claims=request.verify_claims,
        )
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/traces/query")
    def list_query_traces(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        q: Annotated[str, Query()] = "",
        status: Annotated[str, Query()] = "all",
    ) -> dict[str, Any]:
        trace_result = read_trace_jsonl(
            service.settings.log_dir / "query_trace.jsonl",
            trace_type="query",
        )
        filtered = _filter_traces(trace_result.records, query_text=q, status=status, kind="query")
        page = filtered[offset : offset + limit]
        return {
            "total": len(filtered),
            "raw_total": len(trace_result.records),
            "limit": limit,
            "offset": offset,
            "records": page,
            "invalid_lines": list(trace_result.invalid_lines),
            "missing": trace_result.missing,
        }

    @router.get("/traces/ingestion")
    def list_ingestion_traces(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        q: Annotated[str, Query()] = "",
        status: Annotated[str, Query()] = "all",
    ) -> dict[str, Any]:
        trace_result = read_trace_jsonl(
            service.settings.log_dir / "ingestion_trace.jsonl",
            trace_type="ingestion",
        )
        filtered = _filter_traces(
            trace_result.records, query_text=q, status=status, kind="ingestion"
        )
        page = filtered[offset : offset + limit]
        return {
            "total": len(filtered),
            "raw_total": len(trace_result.records),
            "limit": limit,
            "offset": offset,
            "records": page,
            "invalid_lines": list(trace_result.invalid_lines),
            "missing": trace_result.missing,
        }

    @router.post("/mcp/rpc", response_model=McpRpcResponse)
    def mcp_rpc(message: dict[str, Any]) -> McpRpcResponse:
        stderr_logs: list[str] = []
        server = build_mcp_server()
        started = time.perf_counter()
        response = server.handle_message(message, error_reporter=stderr_logs.append)
        elapsed_ms = (time.perf_counter() - started) * 1000
        return McpRpcResponse(
            response=response,
            elapsed_ms=round(elapsed_ms, 2),
            stderr_logs=stderr_logs,
        )

    @router.get("/evaluation/datasets")
    def list_evaluation_datasets() -> dict[str, Any]:
        datasets = _discover_golden_datasets(service.settings.data_dir)
        return {
            "datasets": datasets,
            "demo_readonly": demo_readonly,
            "defaults": {
                "dense_weight": service.settings.retrieval_dense_weight,
                "sparse_weight": service.settings.retrieval_sparse_weight,
                "min_score": service.settings.no_answer_min_score,
                "top_k": service.settings.retrieval_top_k,
                "candidate_multiplier": service.settings.retrieval_candidate_multiplier,
                "reranker_provider": _normalize_eval_reranker(service.settings.reranker_provider),
                "retrieval_mode": "standard",
                "agentic_max_steps": 3,
            },
            "reranker_capability": current_reranker_capability(service.settings),
        }

    @router.post("/evaluation/run")
    def run_evaluation(request: EvaluationRunRequest) -> dict[str, Any]:
        normalized_provider = request.quality_provider.strip().lower()
        if demo_readonly and normalized_provider != "none":
            raise DemoReadOnlyError()
        resolved = _resolve_safe_golden_path(
            request.golden_path,
            data_dir=service.settings.data_dir,
        )
        if resolved is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "golden_path must reference a .jsonl file within the allowed data directory."
                ),
            )
        effective_dense = (
            request.dense_weight
            if request.dense_weight is not None
            else service.settings.retrieval_dense_weight
        )
        if request.sparse_weight is not None:
            effective_sparse = request.sparse_weight
        elif request.dense_weight is not None:
            effective_sparse = round(max(0.0, 1.0 - request.dense_weight), 4)
        else:
            effective_sparse = service.settings.retrieval_sparse_weight
        if effective_dense + effective_sparse <= 0:
            raise HTTPException(
                status_code=400,
                detail="dense_weight and sparse_weight cannot both be zero.",
            )
        effective_min_score = (
            request.min_score
            if request.min_score is not None
            else service.settings.no_answer_min_score
        )
        effective_multiplier = (
            request.candidate_multiplier
            if request.candidate_multiplier is not None
            else service.settings.retrieval_candidate_multiplier
        )
        if request.reranker_provider is not None:
            requested_reranker = request.reranker_provider.strip().lower()
            if requested_reranker in {"cross-encoder", "crossencoder"}:
                requested_reranker = "cross_encoder"
            if requested_reranker not in {"none", "cross_encoder"}:
                raise HTTPException(
                    status_code=400,
                    detail="reranker_provider must be 'none' or 'cross_encoder'.",
                )
            effective_reranker = requested_reranker
        else:
            effective_reranker = _normalize_eval_reranker(service.settings.reranker_provider)

        if request.retrieval_mode is not None:
            requested_mode = request.retrieval_mode.strip().lower()
            if requested_mode not in {"standard", "agentic"}:
                raise HTTPException(
                    status_code=400,
                    detail="retrieval_mode must be 'standard' or 'agentic'.",
                )
            effective_mode = requested_mode
        else:
            effective_mode = "standard"
        effective_max_steps = (
            request.agentic_max_steps if request.agentic_max_steps is not None else 3
        )

        eval_settings = replace(
            service.settings,
            retrieval_dense_weight=effective_dense,
            retrieval_sparse_weight=effective_sparse,
            no_answer_min_score=effective_min_score,
            retrieval_candidate_multiplier=effective_multiplier,
            reranker_provider=effective_reranker,
        )

        warmup_ms = 0.0
        reranker_cache_hit: bool | None = None
        eval_factories = service.factories

        if effective_reranker == "cross_encoder":
            capability = current_reranker_capability(eval_settings)
            if not capability.get("available", False):
                raise HTTPException(
                    status_code=400,
                    detail=str(
                        capability.get("reason") or "当前环境未安装本地精排依赖，无法开启本地精排。"
                    ),
                )
            cached_reranker = get_cached_cross_encoder(
                eval_settings.reranker_model,
                eval_settings.reranker_max_length,
            )
            was_ready = cached_reranker.warmup_state == "ready"
            warm_started = time.perf_counter()
            warm_state = cached_reranker.warm_up(wait=True, retry_failed=True)
            warmup_ms = round((time.perf_counter() - warm_started) * 1000, 1)
            if warm_state != "ready":
                raise HTTPException(
                    status_code=503,
                    detail="本地精排模型预热加载失败，请检查本机模型缓存或运行环境。",
                )
            reranker_cache_hit = was_ready

            def _build_eval_pipeline(
                target_settings: Settings,
                *,
                _reranker: CrossEncoderReranker = cached_reranker,
            ) -> Any:
                if service.factories.retrieval_pipeline is create_retrieval_pipeline:
                    return create_retrieval_pipeline(target_settings, reranker=_reranker)
                pipeline = service.factories.retrieval_pipeline(target_settings)
                if hasattr(pipeline, "reranker"):
                    pipeline.reranker = _reranker
                return pipeline

            eval_factories = replace(service.factories, retrieval_pipeline=_build_eval_pipeline)

        has_override = (
            request.dense_weight is not None
            or request.sparse_weight is not None
            or request.min_score is not None
            or request.candidate_multiplier is not None
            or request.reranker_provider is not None
            or effective_reranker == "cross_encoder"
        )
        eval_service = (
            DashboardService(eval_settings, factories=eval_factories) if has_override else service
        )
        eval_started = time.perf_counter()
        result = eval_service.run_evaluation(
            resolved,
            top_k=request.top_k,
            quality_provider=normalized_provider,
            confirmed_external=request.confirmed_external,
            retrieval_mode=effective_mode,
            agentic_max_steps=effective_max_steps,
            include_claim_verification=True,
        ).to_dict()
        eval_elapsed_ms = round((time.perf_counter() - eval_started) * 1000, 1)
        payload = result.get("payload")
        if result.get("status") == "ok" and isinstance(payload, dict):
            payload["retrieval_params"] = {
                "dense_weight": effective_dense,
                "sparse_weight": effective_sparse,
                "min_score": effective_min_score,
                "top_k": request.top_k,
                "candidate_multiplier": effective_multiplier,
                "reranker_provider": effective_reranker,
                "reranker_model": (
                    eval_settings.reranker_model if effective_reranker == "cross_encoder" else None
                ),
                "retrieval_mode": effective_mode,
                "agentic_max_steps": effective_max_steps if effective_mode == "agentic" else None,
            }
            payload["timing"] = {
                "total_ms": round(warmup_ms + eval_elapsed_ms, 1),
                "eval_ms": eval_elapsed_ms,
                "warmup_ms": warmup_ms,
                "reranker_cache_hit": reranker_cache_hit,
            }
        return result

    return router


def _normalize_eval_reranker(provider: str) -> str:
    normalized = provider.strip().lower()
    if normalized in {"cross_encoder", "cross-encoder", "crossencoder"}:
        return "cross_encoder"
    return "none"


def _probe_local_reranker_capability(settings: Settings) -> dict[str, Any]:
    has_st = importlib.util.find_spec("sentence_transformers") is not None
    has_torch = importlib.util.find_spec("torch") is not None
    model_name = settings.reranker_model
    if not (has_st and has_torch):
        return {
            "available": False,
            "model": model_name,
            "cached_locally": False,
            "reason": "当前环境未安装本地精排依赖（sentence-transformers / torch），无法开启",
        }
    _, cached_locally = resolve_local_cross_encoder_source(model_name)
    return {
        "available": True,
        "model": model_name,
        "cached_locally": cached_locally,
        "reason": None,
    }


def _is_valid_pdf_file(path: Path) -> bool:
    if path.suffix.lower() != ".pdf" or not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(len(PDF_MAGIC)) == PDF_MAGIC
    except OSError:
        return False


def _read_sqlite_stats(db_path: Path) -> dict[str, Any]:
    if not db_path.is_file():
        return {"exists": False, "total": 0, "by_status": {}, "recent": []}
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ingestion_history'"
        ).fetchone()
        if table is None:
            return {"exists": True, "total": 0, "by_status": {}, "recent": []}
        counts = connection.execute(
            "SELECT status, COUNT(*) AS count FROM ingestion_history GROUP BY status"
        ).fetchall()
        by_status = {str(row["status"]): int(row["count"]) for row in counts}
        recent_rows = connection.execute(
            """
            SELECT file_hash, file_path, file_size, status, processed_at, error_msg, chunk_count
            FROM ingestion_history
            ORDER BY processed_at DESC
            LIMIT 20
            """
        ).fetchall()
        recent = [
            {
                "file_hash": str(row["file_hash"]),
                "file_name": Path(str(row["file_path"])).name,
                "file_path": str(row["file_path"]),
                "file_size": int(row["file_size"]),
                "status": str(row["status"]),
                "processed_at": str(row["processed_at"]),
                "error_msg": row["error_msg"],
                "chunk_count": row["chunk_count"],
            }
            for row in recent_rows
        ]
        return {
            "exists": True,
            "total": sum(by_status.values()),
            "by_status": by_status,
            "recent": recent,
        }
    except sqlite3.Error:
        return {"exists": True, "total": 0, "by_status": {}, "recent": [], "error": "sqlite_error"}
    finally:
        connection.close()


def _can_use_local_read_cache(service: DashboardService) -> bool:
    return (
        service.settings.vector_store_provider.strip().lower() == "local_chroma"
        and service.settings.sparse_store_provider.strip().lower() == "bm25"
        and service.factories.manifest_store is create_manifest_store
        and service.factories.vector_store is create_vector_store
        and service.factories.bm25 is create_bm25
    )


def _file_stat_token(path: Path) -> tuple[bool, int, int]:
    try:
        stat = path.stat()
    except OSError:
        return (False, 0, 0)
    return (True, stat.st_mtime_ns, stat.st_size)


def _storage_fingerprint(settings: Settings) -> tuple[tuple[bool, int, int], ...]:
    data_dir = settings.data_dir
    return (
        _file_stat_token(data_dir / "db" / "manifests" / "index.json"),
        _file_stat_token(data_dir / "db" / "chroma" / "records.json"),
        _file_stat_token(data_dir / "db" / "bm25" / "index.json"),
        _file_stat_token(data_dir / "ingestion_history.sqlite3"),
        _file_stat_token(data_dir / "ingestion_history.sqlite3-wal"),
        _file_stat_token(data_dir / "db" / "ingestion.wal.jsonl"),
    )


def _read_wal_stats(wal_path: Path) -> dict[str, Any]:
    try:
        stat = wal_path.stat()
    except OSError:
        return {"exists": False, "pending_count": 0, "pending": [], "error": None}
    cache_key = (str(wal_path.resolve(strict=False)), stat.st_mtime_ns, stat.st_size)
    with _WAL_STATS_CACHE_LOCK:
        cached = _WAL_STATS_CACHE.get(cache_key)
        if cached is not None:
            _WAL_STATS_CACHE.move_to_end(cache_key)
            return {**cached, "pending": list(cached["pending"])}
    try:
        pending = JsonlIngestionWal(wal_path).pending_entries()
    except IngestionWalError as exc:
        result = {"exists": True, "pending_count": 0, "pending": [], "error": str(exc)}
    else:
        result = {
            "exists": True,
            "pending_count": len(pending),
            "pending": [
                {
                    "transaction_id": entry.transaction_id,
                    "source_path": entry.source_path,
                    "source_name": Path(entry.source_path).name,
                    "collection": entry.collection,
                    "new_ids_count": len(entry.new_ids),
                    "new_manifest_id": entry.new_manifest_id,
                }
                for entry in pending
            ],
            "error": None,
        }
    with _WAL_STATS_CACHE_LOCK:
        _WAL_STATS_CACHE[cache_key] = result
        _WAL_STATS_CACHE.move_to_end(cache_key)
        while len(_WAL_STATS_CACHE) > _WAL_STATS_CACHE_MAX:
            _WAL_STATS_CACHE.popitem(last=False)
    return {**result, "pending": list(result["pending"])}


def _extract_parser_meta(chunk_ids: list[str], vector_store: Any, bm25: Any) -> dict[str, Any]:
    if not chunk_ids:
        return {}
    records = vector_store.get_by_ids(chunk_ids) or bm25.get_by_ids(chunk_ids)
    if not records:
        return {}
    return _parser_meta_from_metadata(dict(records[0].metadata))


def _parser_meta_from_chunks(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    for chunk in chunks:
        metadata = chunk.get("metadata")
        if isinstance(metadata, dict) and metadata:
            return _parser_meta_from_metadata(metadata)
    return {}


def _parser_meta_from_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "parser",
        "page_count",
        "fallback_used",
        "hybrid_mode",
        "hybrid_physical_pages",
        "hybrid_mapped_blocks",
        "hybrid_low_confidence_blocks",
        "pdf_quality",
        "parser_attempts",
    )
    return {key: metadata[key] for key in keys if key in metadata}


def _filter_traces(
    records: tuple[dict[str, Any], ...],
    *,
    query_text: str,
    status: str,
    kind: str,
) -> list[dict[str, Any]]:
    needle = query_text.strip().lower()
    normalized_status = status.strip().lower()
    matched: list[dict[str, Any]] = []
    for record in records:
        stages = record.get("stages", [])
        if not isinstance(stages, list):
            stages = []
        if not _matches_trace_status(stages, normalized_status, kind=kind):
            continue
        if needle:
            serialized = json.dumps(record, ensure_ascii=False).lower()
            if needle not in serialized:
                continue
        matched.append(record)
    return matched


def _matches_trace_status(stages: list[dict[str, Any]], status: str, *, kind: str) -> bool:
    if status in {"", "all"}:
        return True
    has_error = any(bool(stage.get("error")) or stage.get("stage") == "error" for stage in stages)
    if status == "error":
        return has_error
    if kind == "query":
        no_answer_stage = next((s for s in stages if s.get("stage") == "no_answer"), None)
        answerable = (
            bool(no_answer_stage.get("details", {}).get("answerable"))
            if isinstance(no_answer_stage, dict)
            else not has_error
        )
        if status == "answerable":
            return answerable and not has_error
        if status == "no_answer":
            return not answerable
        if status == "fallback":
            rerank_stage = next((s for s in stages if s.get("stage") == "rerank"), None)
            return bool(
                isinstance(rerank_stage, dict) and rerank_stage.get("details", {}).get("fallback")
            )
    if kind == "ingestion":
        if status == "ok":
            return not has_error
        if status == "fallback":
            load_stage = next((s for s in stages if s.get("stage") == "load"), None)
            return bool(
                isinstance(load_stage, dict) and load_stage.get("details", {}).get("fallback_used")
            )
    return True


def _discover_golden_datasets(data_dir: Path) -> list[dict[str, Any]]:
    candidates: list[tuple[str, Path]] = []
    for root in (data_dir / "golden", REPO_ROOT / "data" / "golden"):
        if root.is_dir():
            for file_path in sorted(root.glob("*.jsonl")):
                candidates.append((file_path.name, file_path))
    for bench_root in (data_dir / "benchmarks", REPO_ROOT / "data" / "benchmarks"):
        if bench_root.is_dir():
            for file_path in sorted(bench_root.glob("*/*golden*.jsonl")):
                candidates.append((f"{file_path.parent.name} / {file_path.name}", file_path))

    seen: set[Path] = set()
    datasets: list[dict[str, Any]] = []
    for display_name, file_path in candidates:
        resolved = file_path.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        try:
            raw_lines = resolved.read_text(encoding="utf-8").splitlines()
            lines = [line for line in raw_lines if line.strip()]
            case_count = len(lines)
        except OSError:
            case_count = 0
        try:
            display_path = resolved.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            display_path = str(resolved)
        datasets.append(
            {
                "name": display_name,
                "path": display_path,
                "case_count": case_count,
            }
        )
    return datasets


def _resolve_safe_golden_path(raw_path: str, *, data_dir: Path) -> Path | None:
    if not raw_path or "\x00" in raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = REPO_ROOT / candidate
    resolved = candidate.resolve(strict=False)
    if resolved.suffix.lower() != ".jsonl":
        return None
    allowed_roots = [
        data_dir.resolve(strict=False),
        (REPO_ROOT / "data").resolve(strict=False),
    ]
    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        return None
    return resolved
