# 功能：封装检索管线的阶段化 SSE 事件流生成、引用文档映射与离线平滑降级逻辑。
from __future__ import annotations

import asyncio
import inspect
import json
import threading
import time
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from agent_mini.core.types import IndexManifest, TraceContext, TraceStage
from agent_mini.dashboard.services import DashboardService
from agent_mini.retrieval.agentic import (
    AgenticRetrievalOrchestrator,
    AgentStepRecord,
)
from agent_mini.retrieval.claim_verifier import (
    ClaimVerificationReport,
    build_extractive_summary,
    verify_answer_claims,
)

STAGE_LABELS: dict[str, str] = {
    "started": "初始化混合检索管线",
    "agent_plan": "多跳子问题规划",
    "agent_search": "多跳并行检索与融合",
    "agent_expand": "上下文相邻分块扩窗",
    "dense_retrieve": "向量语义召回 (Dense)",
    "sparse_retrieve": "BM25 词法召回 (Sparse)",
    "fusion": "RRF 多路融合",
    "candidate_selection": "候选策略筛选",
    "rerank": "精排重打分 (Rerank)",
    "no_answer": "拒答阈值门控判定",
    "answer_synthesis": "LLM 答案合成",
    "claim_verify": "句级引证核验",
    "error": "执行异常",
}

NO_ANSWER_EXPLANATIONS: dict[str, str] = {
    "insufficient_sources": "命中文档来源数低于最小来源数门槛（min_sources），不足以形成可靠依据。",
    "low_score": "最高向量相似度分数低于置信阈值（min_score），系统主动拒答以防幻觉。",
    "low_rerank_score": "精排置信分数低于模型阈值（min_rerank_score），判定与问题相关性不足。",
    "missing_citations": "未提取到可追溯的文档引用（citation_required=true），禁止输出无依据结论。",
}


def format_sse(event: str, data: dict[str, Any]) -> str:
    """Serialize one Server-Sent Events frame."""
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {encoded}\n\n"


def normalize_pages(metadata: dict[str, Any], fallback_page: Any = None) -> list[int]:
    """Extract sorted 1-based physical page numbers from chunk metadata."""
    pages: list[int] = []
    raw_pages = metadata.get("pages")
    if isinstance(raw_pages, list):
        for item in raw_pages:
            if isinstance(item, int) and not isinstance(item, bool) and item >= 1:
                pages.append(item)
    candidate = metadata.get("page", fallback_page)
    if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate >= 1:
        pages.append(candidate)
    elif isinstance(candidate, str) and candidate.strip().isdigit():
        parsed = int(candidate.strip())
        if parsed >= 1:
            pages.append(parsed)
    return sorted(set(pages))


def _manifest_lookup(
    manifests: Sequence[IndexManifest],
) -> tuple[
    dict[tuple[str, str], IndexManifest],
    dict[str, IndexManifest],
    dict[str, IndexManifest],
]:
    by_col_source: dict[tuple[str, str], IndexManifest] = {}
    by_source: dict[str, IndexManifest] = {}
    by_resolved: dict[str, IndexManifest] = {}
    for manifest in manifests:
        by_col_source[(manifest.collection, manifest.source_path)] = manifest
        by_source[manifest.source_path] = manifest
        try:
            resolved = str(Path(manifest.source_path).resolve(strict=False)).lower()
            by_resolved[resolved] = manifest
        except OSError:
            pass
    return by_col_source, by_source, by_resolved


def _resolve_manifest(
    source: str | None,
    collection: str | None,
    lookups: tuple[
        dict[tuple[str, str], IndexManifest],
        dict[str, IndexManifest],
        dict[str, IndexManifest],
    ],
) -> IndexManifest | None:
    if not source:
        return None
    by_col_source, by_source, by_resolved = lookups
    if collection and (collection, source) in by_col_source:
        return by_col_source[(collection, source)]
    if source in by_source:
        return by_source[source]
    try:
        resolved = str(Path(source).resolve(strict=False)).lower()
        if resolved in by_resolved:
            return by_resolved[resolved]
    except OSError:
        pass
    return None


def _is_pdf_file_ready(source_path: str) -> bool:
    if not source_path or "\x00" in source_path:
        return False
    candidate = Path(source_path)
    return candidate.suffix.lower() == ".pdf" and candidate.is_file()


def enrich_retrieval_payload(
    payload: dict[str, Any],
    manifests: Sequence[IndexManifest],
    *,
    collection: str | None = None,
) -> dict[str, Any]:
    """Attach document_id, physical pages list, and pdf_available to results and citations."""
    lookups = _manifest_lookup(manifests)
    chunk_meta_by_id: dict[str, dict[str, Any]] = {}
    enriched_results: list[dict[str, Any]] = []

    for raw_result in payload.get("results", []):
        result = dict(raw_result)
        metadata = dict(result.get("metadata") or {})
        source = str(metadata.get("source") or metadata.get("source_path") or "")
        item_collection = str(metadata.get("collection") or collection or "") or None
        manifest = _resolve_manifest(source, item_collection, lookups)
        pages = normalize_pages(metadata)
        result["pages"] = pages
        result["page"] = pages[0] if pages else metadata.get("page")
        result["document_id"] = manifest.document_id if manifest is not None else None
        result["pdf_available"] = (
            _is_pdf_file_ready(manifest.source_path) if manifest is not None else False
        )
        result["source_name"] = Path(source).name if source else "unknown"
        chunk_meta_by_id[str(result.get("chunk_id", ""))] = {
            "document_id": result["document_id"],
            "pages": pages,
            "pdf_available": result["pdf_available"],
            "source_name": result["source_name"],
        }
        enriched_results.append(result)

    enriched_citations: list[dict[str, Any]] = []
    for raw_citation in payload.get("citations", []):
        citation = dict(raw_citation)
        chunk_id = str(citation.get("chunk_id", ""))
        linked = chunk_meta_by_id.get(chunk_id)
        if linked is not None:
            citation["document_id"] = linked["document_id"]
            citation["pages"] = linked["pages"]
            citation["pdf_available"] = linked["pdf_available"]
            citation["source_name"] = linked["source_name"]
        else:
            source = str(citation.get("source") or "")
            manifest = _resolve_manifest(source, collection, lookups)
            pages = normalize_pages({}, fallback_page=citation.get("page"))
            citation["document_id"] = manifest.document_id if manifest is not None else None
            citation["pages"] = pages
            citation["pdf_available"] = (
                _is_pdf_file_ready(manifest.source_path) if manifest is not None else False
            )
            citation["source_name"] = Path(source).name if source else "unknown"
        enriched_citations.append(citation)

    updated = dict(payload)
    updated["results"] = enriched_results
    updated["citations"] = enriched_citations
    return updated


class _TeeTraceLogger:
    """Capture the completed TraceContext while delegating persistence to the real logger."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_trace: TraceContext | None = None

    def write(self, trace: TraceContext) -> None:
        self.last_trace = trace
        if self._inner is not None:
            self._inner.write(trace)


def _stage_to_event_payload(stage: TraceStage) -> dict[str, Any]:
    return {
        "stage": stage.stage,
        "label": STAGE_LABELS.get(stage.stage, stage.stage),
        "method": stage.method,
        "elapsed_ms": round(stage.elapsed_ms, 2),
        "status": "error" if stage.error else "done",
        "details": stage.details,
        "error": stage.error,
    }


def _build_trace_summary(trace: TraceContext | None, total_elapsed_ms: float) -> dict[str, Any]:
    if trace is None:
        return {
            "trace_id": None,
            "total_elapsed_ms": round(total_elapsed_ms, 2),
            "stage_timings": [],
            "rerank_fallback": False,
            "rerank_reason": None,
            "warmup_state": None,
        }
    rerank_stage = next((s for s in trace.stages if s.stage == "rerank"), None)
    rerank_details = rerank_stage.details if rerank_stage is not None else {}
    return {
        "trace_id": trace.trace_id,
        "started_at": trace.started_at,
        "finished_at": trace.finished_at,
        "total_elapsed_ms": round(total_elapsed_ms, 2),
        "stage_timings": [
            {
                "stage": s.stage,
                "label": STAGE_LABELS.get(s.stage, s.stage),
                "method": s.method,
                "elapsed_ms": round(s.elapsed_ms, 2),
            }
            for s in trace.stages
        ],
        "rerank_fallback": bool(rerank_details.get("fallback", False)),
        "rerank_reason": rerank_details.get("reason"),
        "warmup_state": rerank_details.get("warmup_state"),
    }


def _chunk_text_deltas(text: str, chunk_size: int = 18) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def _supports_stage_callback(query_fn: Any) -> bool:
    try:
        params = inspect.signature(query_fn).parameters
    except (TypeError, ValueError):
        return False
    return "stage_callback" in params


async def stream_query_events(
    service: DashboardService,
    *,
    query: str,
    top_k: int,
    collection: str | None = None,
    mode: str = "standard",
    max_steps: int = 3,
    verify_claims: bool = False,
    delta_delay_seconds: float = 0.012,
) -> AsyncIterator[str]:
    """Execute standard or agentic retrieval and emit structured SSE events per stage/step."""
    cleaned_query = query.strip()
    normalized_mode = "agentic" if mode.strip().lower() == "agentic" else "standard"
    effective_verify = verify_claims or normalized_mode == "agentic"
    started = time.perf_counter()
    yield format_sse(
        "stage",
        {
            "stage": "started",
            "label": (
                "初始化 Agentic 多跳检索编排器"
                if normalized_mode == "agentic"
                else STAGE_LABELS["started"]
            ),
            "method": (
                "AgenticRetrievalOrchestrator"
                if normalized_mode == "agentic"
                else "RetrievalPipeline"
            ),
            "elapsed_ms": 0.0,
            "status": "running",
            "details": {
                "query": cleaned_query,
                "top_k": top_k,
                "collection": collection,
                "mode": normalized_mode,
                "max_steps": max_steps if normalized_mode == "agentic" else 1,
            },
            "error": None,
        },
    )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    emitted_stages: list[dict[str, Any]] = []
    emitted_steps: list[dict[str, Any]] = []

    def on_stage(stage: TraceStage) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("stage", _stage_to_event_payload(stage)))

    def on_step(step: AgentStepRecord) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("agent_step", step.to_dict()))

    def worker() -> None:
        try:
            pipeline = service.factories.retrieval_pipeline(service.settings)
            manifest_store = service.factories.manifest_store(service.settings)
            manifests = manifest_store.list_all()
            if normalized_mode == "agentic":
                orchestrator = AgenticRetrievalOrchestrator(
                    pipeline=pipeline,
                    manifests=manifests,
                    max_steps=max_steps,
                )
                agentic_result = orchestrator.run(
                    cleaned_query,
                    top_k=top_k,
                    collection=collection,
                    max_steps=max_steps,
                    include_extractive_summary=effective_verify,
                    verify_claims=False,  # verified after enrichment so document_id/pages align
                    step_callback=on_step,
                    stage_callback=on_stage,
                )
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    (
                        "complete",
                        (
                            agentic_result.response,
                            manifests,
                            agentic_result.trace,
                            agentic_result.answer_source,
                            agentic_result.sub_queries,
                            agentic_result.planner,
                        ),
                    ),
                )
                return

            tee_logger: _TeeTraceLogger | None = None
            original_logger = getattr(pipeline, "trace_logger", None)
            if hasattr(pipeline, "trace_logger"):
                tee_logger = _TeeTraceLogger(original_logger)
                pipeline.trace_logger = tee_logger
            try:
                if _supports_stage_callback(pipeline.query):
                    response = pipeline.query(
                        cleaned_query,
                        top_k=top_k,
                        collection=collection,
                        stage_callback=on_stage,
                    )
                else:
                    response = pipeline.query(
                        cleaned_query,
                        top_k=top_k,
                        collection=collection,
                    )
            finally:
                if tee_logger is not None:
                    pipeline.trace_logger = original_logger
            captured_trace = tee_logger.last_trace if tee_logger is not None else None
            answer_source = (
                "llm"
                if isinstance(getattr(response, "answer", None), str)
                and str(response.answer).strip()
                else None
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                ("complete", (response, manifests, captured_trace, answer_source, [], None)),
            )
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

    thread = threading.Thread(target=worker, name="agent-mini-sse-query", daemon=True)
    thread.start()

    response = None
    manifests: list[IndexManifest] = []
    captured_trace: TraceContext | None = None
    answer_source: str | None = None
    sub_queries: list[str] = []
    planner_kind: str | None = None

    while True:
        kind, item = await queue.get()
        if kind == "stage":
            emitted_stages.append(item)
            yield format_sse("stage", item)
        elif kind == "agent_step":
            emitted_steps.append(item)
            yield format_sse("agent_step", item)
        elif kind == "error":
            elapsed_ms = (time.perf_counter() - started) * 1000
            yield format_sse(
                "error",
                {
                    "code": "retrieval_failed",
                    "error_type": item.__class__.__name__,
                    "message": "检索执行失败，请检查配置或查看服务日志。",
                },
            )
            yield format_sse(
                "done",
                {
                    "trace_id": None,
                    "answerable": False,
                    "no_answer_reason": "retrieval_failed",
                    "elapsed_ms": round(elapsed_ms, 2),
                    "stage_count": len(emitted_stages),
                },
            )
            return
        elif kind == "complete":
            response, manifests, captured_trace, answer_source, sub_queries, planner_kind = item
            break

    total_elapsed_ms = (time.perf_counter() - started) * 1000
    if not emitted_stages and captured_trace is not None:
        for stage in captured_trace.stages:
            stage_payload = _stage_to_event_payload(stage)
            emitted_stages.append(stage_payload)
            yield format_sse("stage", stage_payload)
    elif not emitted_stages:
        synthesized = {
            "stage": "no_answer",
            "label": STAGE_LABELS["no_answer"],
            "method": "thresholds",
            "elapsed_ms": round(total_elapsed_ms, 2),
            "status": "done",
            "details": {
                "answerable": bool(response.answerable),
                "reason": response.no_answer_reason,
            },
            "error": None,
        }
        emitted_stages.append(synthesized)
        yield format_sse("stage", synthesized)

    raw_payload = response.to_dict() if hasattr(response, "to_dict") else dict(response)
    enriched = enrich_retrieval_payload(raw_payload, manifests, collection=collection)
    trace_summary = _build_trace_summary(captured_trace, total_elapsed_ms)

    answer_text = enriched.get("answer")
    if (
        enriched.get("answerable")
        and effective_verify
        and not (isinstance(answer_text, str) and answer_text.strip())
    ):
        extractive = build_extractive_summary(
            cleaned_query,
            enriched.get("results", []),
            enriched.get("citations", []),
            max_sentences=4,
            sub_queries=sub_queries or None,
        )
        if extractive:
            answer_text = extractive
            answer_source = "extractive"

    results_event_payload: dict[str, Any] = {
        "query": cleaned_query,
        "collection": collection,
        "top_k": top_k,
        "answerable": bool(enriched.get("answerable", False)),
        "no_answer_reason": enriched.get("no_answer_reason"),
        "results": enriched.get("results", []),
        "citations": enriched.get("citations", []),
        "trace_id": trace_summary.get("trace_id"),
        "trace_summary": trace_summary,
        "stages": emitted_stages,
    }
    if normalized_mode == "agentic" or effective_verify:
        results_event_payload["mode"] = normalized_mode
        results_event_payload["answer_source"] = answer_source
        if normalized_mode == "agentic":
            results_event_payload["agent_steps"] = emitted_steps
            results_event_payload["sub_queries"] = sub_queries
            results_event_payload["planner"] = planner_kind

    yield format_sse("results", results_event_payload)

    verification_report: ClaimVerificationReport | None = None
    if enriched.get("answerable"):
        if isinstance(answer_text, str) and answer_text.strip():
            accumulated = 0
            for index, delta in enumerate(_chunk_text_deltas(answer_text)):
                accumulated += len(delta)
                yield format_sse(
                    "answer_delta",
                    {
                        "index": index,
                        "delta": delta,
                        "accumulated_length": accumulated,
                    },
                )
                if delta_delay_seconds > 0:
                    await asyncio.sleep(delta_delay_seconds)
            if effective_verify:
                verification_report = verify_answer_claims(
                    answer_text,
                    enriched.get("results", []),
                    enriched.get("citations", []),
                    answer_source=answer_source or "extractive",
                )
                if normalized_mode == "agentic":
                    verify_step = AgentStepRecord(
                        step_index=len(emitted_steps) + 1,
                        action="verify_claims",
                        tool="claim_verifier",
                        title=(
                            f"句级引证核验：{verification_report.supported_count}/"
                            f"{verification_report.total_claims} 句有原文支撑"
                        ),
                        status="done",
                        elapsed_ms=verification_report.elapsed_ms,
                        summary=(
                            f"已验证 {verification_report.supported_count} 句 · "
                            f"部分支撑 {verification_report.weak_count} 句 · "
                            f"待核实 {verification_report.unsupported_count} 句"
                        ),
                        input={
                            "claim_count": verification_report.total_claims,
                            "answer_source": verification_report.answer_source,
                        },
                        output={
                            "supported_count": verification_report.supported_count,
                            "weak_count": verification_report.weak_count,
                            "unsupported_count": verification_report.unsupported_count,
                            "supported_ratio": verification_report.supported_ratio,
                            "grounded_ratio": verification_report.grounded_ratio,
                        },
                    )
                    emitted_steps.append(verify_step.to_dict())
                    yield format_sse("agent_step", verify_step.to_dict())
                yield format_sse("verification", verification_report.to_dict())
        else:
            yield format_sse(
                "synthesis_skipped",
                {
                    "reason": (
                        "llm_answer_disabled"
                        if not service.settings.llm_answer_enabled
                        else "empty_answer"
                    ),
                    "message": (
                        "当前未开启外部 LLM 答案合成（离线安全模式），"
                        "已直接展示高置信检索证据与可溯源引用。"
                    ),
                    "evidence_count": len(enriched.get("results", [])),
                },
            )
    else:
        reason = str(enriched.get("no_answer_reason") or "unknown")
        no_answer_stage = next((s for s in emitted_stages if s.get("stage") == "no_answer"), None)
        details = dict(no_answer_stage.get("details", {})) if no_answer_stage else {}
        yield format_sse(
            "no_answer",
            {
                "reason": reason,
                "explanation": NO_ANSWER_EXPLANATIONS.get(
                    reason,
                    "检索结果未满足系统可回答门控条件，已触发安全拒答。",
                ),
                "thresholds": {
                    "min_score": details.get("min_score", service.settings.no_answer_min_score),
                    "confidence_score": details.get("confidence_score"),
                    "min_rerank_score": details.get(
                        "min_rerank_score", service.settings.no_answer_min_rerank_score
                    ),
                    "rerank_confidence_score": details.get("rerank_confidence_score"),
                    "min_sources": details.get(
                        "min_sources", service.settings.no_answer_min_sources
                    ),
                    "citation_required": details.get(
                        "citation_required", service.settings.citation_required
                    ),
                },
            },
        )

    final_elapsed_ms = (time.perf_counter() - started) * 1000
    done_payload: dict[str, Any] = {
        "trace_id": trace_summary.get("trace_id"),
        "answerable": bool(enriched.get("answerable", False)),
        "no_answer_reason": enriched.get("no_answer_reason"),
        "elapsed_ms": round(final_elapsed_ms, 2),
        "stage_count": len(emitted_stages),
    }
    if normalized_mode == "agentic" or effective_verify:
        done_payload["mode"] = normalized_mode
        done_payload["step_count"] = len(emitted_steps)
        if verification_report is not None:
            done_payload["supported_ratio"] = verification_report.supported_ratio
    yield format_sse("done", done_payload)
