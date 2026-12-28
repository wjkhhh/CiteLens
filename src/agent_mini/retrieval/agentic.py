# 功能：实现 Agentic Multi-hop 检索编排器，支持子查询拆解、相邻扩窗与多路融合。
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from agent_mini.core.text_tokens import tokenize_bilingual
from agent_mini.core.types import (
    ChunkRecord,
    Citation,
    IndexManifest,
    RetrievalResult,
    TraceContext,
    TraceStage,
)
from agent_mini.ingestion.image_captions import normalize_image_captions
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.retrieval.claim_verifier import (
    ClaimVerificationReport,
    build_extractive_summary,
    clean_evidence_text,
    verify_answer_claims,
)
from agent_mini.retrieval.pipeline import RetrievalPipeline, RetrievalResponse

DEFAULT_MAX_STEPS = 3
MIN_AGENTIC_STEPS = 2
MAX_AGENTIC_STEPS = 4

_QUESTION_SPLIT_RE = re.compile(r"[？?；;]+")
_COMPARE_SPLIT_RE = re.compile(
    r"(?:对比|比较)\s*(.+?)\s*(?:和|与|以及|跟)\s*(.+?)(?:的|在|有何|有什么|之间|$)"
)
_CONJUNCTION_SPLIT_RE = re.compile(r"(?:以及|同时|还有|另外)")
_TRUNCATED_END_RE = re.compile(r"[:：、,，(（\-]$")
_BOOK_TITLE_RE = re.compile(r"《([^》]{2,30})》")
_ANAPHORIC_FOLLOWUP_RE = re.compile(
    r"^(?:它|它们|其|其中|这|这些|该|二者|两者|各自|分别|并|并且|同时|以及|为什么|为何|如何|怎样|有何|有什么)"
)
_GENERIC_FOLLOWUP_TERMS = frozenset(
    {
        "分别",
        "各自",
        "含义",
        "意思",
        "作用",
        "职责",
        "控制",
        "区别",
        "不同",
        "差异",
        "特点",
        "优缺",
        "缺点",
        "优点",
        "优势",
        "方法",
        "步骤",
        "问题",
        "原因",
        "表现",
        "影响",
        "解决",
        "实现",
        "机制",
        "原理",
        "过程",
        "类型",
        "内容",
        "要求",
        "措施",
        "构成",
        "组成",
        "关系",
        "举例",
        "代表",
    }
)

AGENTIC_PLAN_SYSTEM_PROMPT = (
    "You are a query planning module for a local PDF RAG workbench. "
    "Split complex, multi-part, or cross-document questions into 1 to 3 concise search "
    "sub-queries in the user's language. Return strict JSON only: "
    '{"sub_queries": ["..."], "rationale": "..."}.'
)

AGENTIC_ANSWER_SYSTEM_PROMPT = (
    "You are a grounded RAG answer synthesis layer. Answer ONLY using the provided evidence "
    "snippets. Cite supporting snippets inline using [1], [2], etc. Do not invent facts or "
    "numbers absent from the evidence."
)


@dataclass(frozen=True)
class AgentStepHit:
    """Compact traceable hit preview attached to an agent step card."""

    chunk_id: str
    document_id: str | None
    source_name: str
    page: int | None
    pages: list[int]
    score: float | None
    snippet: str
    pdf_available: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AgentStepRecord:
    """One observable step emitted by the Agentic multi-hop orchestrator."""

    step_index: int
    action: str
    tool: str
    title: str
    status: str
    elapsed_ms: float
    summary: str
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    hits: list[AgentStepHit] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["hits"] = [hit.to_dict() for hit in self.hits]
        return payload


@dataclass(frozen=True)
class AgenticRetrievalResult:
    """Complete output of one bounded Agentic multi-hop retrieval run."""

    response: RetrievalResponse
    steps: list[AgentStepRecord]
    verification: ClaimVerificationReport | None
    answer_source: str | None
    planner: str
    sub_queries: list[str]
    trace: TraceContext

    def to_dict(self) -> dict[str, Any]:
        return {
            "response": self.response.to_dict(),
            "steps": [step.to_dict() for step in self.steps],
            "verification": self.verification.to_dict() if self.verification else None,
            "answer_source": self.answer_source,
            "planner": self.planner,
            "sub_queries": list(self.sub_queries),
            "trace_id": self.trace.trace_id,
        }


def decompose_query(
    query: str,
    *,
    llm: BaseLLM | None = None,
    max_sub_queries: int = 3,
) -> tuple[list[str], str, str]:
    """Plan 1..max_sub_queries search clauses using optional LLM with deterministic fallback."""
    cleaned = query.strip()
    if not cleaned:
        return [], "deterministic", "空问题"

    bounded_max = max(1, min(3, max_sub_queries))
    if llm is not None:
        llm_plan = _try_llm_decompose(cleaned, llm=llm, max_sub_queries=bounded_max)
        if llm_plan is not None:
            return llm_plan

    sub_queries, rationale = _deterministic_decompose(cleaned, max_sub_queries=bounded_max)
    return sub_queries, "deterministic", rationale


def _try_llm_decompose(
    query: str,
    *,
    llm: BaseLLM,
    max_sub_queries: int,
) -> tuple[list[str], str, str] | None:
    try:
        raw = llm.generate(
            f"Question: {query}\nMax sub-queries: {max_sub_queries}\nReturn strict JSON.",
            system_prompt=AGENTIC_PLAN_SYSTEM_PROMPT,
        )
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            return None
        parsed = json.loads(raw[start : end + 1])
        raw_items = parsed.get("sub_queries")
        if not isinstance(raw_items, list):
            return None
        cleaned_items: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            if not isinstance(item, str):
                continue
            text = item.strip()
            if len(text) < 3:
                continue
            key = text.casefold()
            if key not in seen:
                seen.add(key)
                cleaned_items.append(text)
            if len(cleaned_items) >= max_sub_queries:
                break
        if not cleaned_items:
            return None
        rationale = str(parsed.get("rationale") or "由 LLM 拆解为多跳子问题").strip()
        return cleaned_items, "llm", rationale
    except Exception:
        return None


def _has_independent_topic(clause: str) -> bool:
    """Return True when a clause carries a concrete topic rather than a pronoun follow-up."""
    stripped = clause.strip(" ，,、？?；;")
    if len(stripped) < 10:
        return False
    # Check if clause starts with an anaphoric pronoun/connector and lacks strong new nouns/entities
    tokens = [tok for tok in tokenize_bilingual(stripped) if tok not in _GENERIC_FOLLOWUP_TERMS]
    has_ascii_entity = bool(re.search(r"[A-Za-z][A-Za-z0-9_-]{1,}|\d{2,}", stripped))
    has_book_title = bool(_BOOK_TITLE_RE.search(stripped))
    if _ANAPHORIC_FOLLOWUP_RE.match(stripped) and not (has_ascii_entity or has_book_title):
        if len(tokens) < 7:
            return False
    return len(tokens) >= 4 or has_ascii_entity or has_book_title


def _deterministic_decompose(query: str, *, max_sub_queries: int = 3) -> tuple[list[str], str]:
    # 1. Explicit multi-question split (e.g. "问题A？问题B？" or "问题A；问题B")
    raw_clauses = [part.strip() for part in _QUESTION_SPLIT_RE.split(query) if part.strip()]
    if len(raw_clauses) >= 2:
        # Only split clauses that carry an independent topic; merge anaphoric follow-ups back
        merged_clauses: list[str] = []
        for clause in raw_clauses:
            if not merged_clauses:
                merged_clauses.append(clause)
            elif _has_independent_topic(clause):
                # Ensure the new clause is actually a distinct topic from previous clause
                prev_tokens = set(tokenize_bilingual(merged_clauses[-1]))
                cur_tokens = set(tokenize_bilingual(clause))
                if _jaccard(prev_tokens, cur_tokens) < 0.32:
                    merged_clauses.append(clause)
                else:
                    merged_clauses[-1] = f"{merged_clauses[-1]}？{clause}"
            else:
                merged_clauses[-1] = f"{merged_clauses[-1]}？{clause}"

        deduped = _dedupe_queries(merged_clauses, max_items=max_sub_queries)
        if len(deduped) >= 2:
            return deduped, f"检测到 {len(deduped)} 个独立主题子问句，拆分并行召回以防单主题挤占"

    # 2. Comparative pattern: "对比 A 和 B ..."
    compare_match = _COMPARE_SPLIT_RE.search(query)
    if compare_match:
        left = compare_match.group(1).strip(" ，,、")
        right = compare_match.group(2).strip(" ，,、")
        tail = query[compare_match.end() :].strip(" ，,、？?")
        if len(left) >= 4 and len(right) >= 4:
            left_tokens = set(tokenize_bilingual(left))
            right_tokens = set(tokenize_bilingual(right))
            if (
                _has_independent_topic(left)
                and _has_independent_topic(right)
                and _jaccard(left_tokens, right_tokens) < 0.35
            ):
                suffix = f" {tail}" if 2 <= len(tail) <= 24 else ""
                sub_a = f"{left}{suffix}".strip()
                sub_b = f"{right}{suffix}".strip()
                return [sub_a, sub_b], "检测到对比型复合问题，拆分两侧对象分别召回"

    # 3. Multiple book/document mentions in one sentence
    titles = _BOOK_TITLE_RE.findall(query)
    unique_titles = list(dict.fromkeys(titles))
    if len(unique_titles) >= 2:
        pieces = _CONJUNCTION_SPLIT_RE.split(query)
        clean_pieces = [p.strip(" ，,、？?") for p in pieces if _has_independent_topic(p)]
        if len(clean_pieces) >= 2:
            deduped = _dedupe_queries(clean_pieces, max_items=max_sub_queries)
            if len(deduped) >= 2:
                return (
                    deduped,
                    f"检测到跨文档查询（涉及 {len(unique_titles)} 份资料），拆分并行召回",
                )

    return [query], "识别为单主题聚焦问句，执行首轮混合检索并按需扩充相邻上下文"


class AgenticRetrievalOrchestrator:
    """Bounded multi-hop orchestrator reusing RetrievalPipeline and document chunk neighbors."""

    def __init__(
        self,
        *,
        pipeline: RetrievalPipeline,
        manifest_store: JsonIndexManifestStore | None = None,
        manifests: Sequence[IndexManifest] | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
    ) -> None:
        self.pipeline = pipeline
        self.max_steps = max(MIN_AGENTIC_STEPS, min(MAX_AGENTIC_STEPS, max_steps))
        self._manifest_store = manifest_store
        self._manifests_cache: list[IndexManifest] | None = (
            list(manifests) if manifests is not None else None
        )
        self._manifest_by_doc_id: dict[str, IndexManifest] = {}
        self._manifest_by_source: dict[str, IndexManifest] = {}
        self._chunk_index_lookup: dict[str, tuple[str, int]] = {}
        self._index_manifests_loaded = False

    def run(
        self,
        query: str,
        *,
        top_k: int = 5,
        collection: str | None = None,
        source: str | None = None,
        max_steps: int | None = None,
        include_extractive_summary: bool = True,
        verify_claims: bool = True,
        step_callback: Callable[[AgentStepRecord], None] | None = None,
        stage_callback: Callable[[TraceStage], None] | None = None,
    ) -> AgenticRetrievalResult:
        cleaned_query = query.strip()
        effective_max_steps = max(
            MIN_AGENTIC_STEPS,
            min(MAX_AGENTIC_STEPS, max_steps if max_steps is not None else self.max_steps),
        )
        trace = TraceContext.start("query")
        steps: list[AgentStepRecord] = []

        def emit_stage(
            stage_name: str,
            method: str,
            elapsed_ms: float,
            details: dict[str, Any],
            error: str | None = None,
        ) -> None:
            trace.record_stage(
                stage_name,
                method=method,
                elapsed_ms=elapsed_ms,
                details=details,
                error=error,
            )
            if stage_callback is not None:
                stage_callback(trace.stages[-1])

        def emit_step(step: AgentStepRecord) -> None:
            steps.append(step)
            if step_callback is not None:
                step_callback(step)

        self._ensure_manifest_index()

        # ------------------------------------------------------------------
        # Step 1: Query Planning (deterministic or optional LLM)
        # ------------------------------------------------------------------
        plan_started = time.perf_counter()
        llm_for_plan = self.pipeline.llm if self.pipeline.enable_answer_synthesis else None
        sub_queries, planner_kind, rationale = decompose_query(
            cleaned_query,
            llm=llm_for_plan,
            max_sub_queries=3,
        )
        if not sub_queries:
            sub_queries = [cleaned_query]
        plan_ms = round((time.perf_counter() - plan_started) * 1000, 2)
        plan_step = AgentStepRecord(
            step_index=len(steps) + 1,
            action="plan_subqueries",
            tool="query_planner",
            title=(
                f"拆解为 {len(sub_queries)} 个子问题并行检索"
                if len(sub_queries) > 1
                else "识别为单焦点问题，规划首轮检索"
            ),
            status="done",
            elapsed_ms=plan_ms,
            summary=rationale,
            input={"query": cleaned_query, "max_steps": effective_max_steps},
            output={
                "planner": planner_kind,
                "decomposed": len(sub_queries) > 1,
                "sub_queries": list(sub_queries),
            },
        )
        emit_step(plan_step)
        emit_stage(
            "agent_plan",
            method=f"agentic_{planner_kind}",
            elapsed_ms=plan_ms,
            details={
                "query": cleaned_query,
                "sub_query_count": len(sub_queries),
                "sub_queries": list(sub_queries),
                "decomposed": len(sub_queries) > 1,
                "max_steps": effective_max_steps,
            },
        )

        # ------------------------------------------------------------------
        # Step 2: Multi-hop Sub-query Retrieval via query_knowledge_hub
        # ------------------------------------------------------------------
        search_started = time.perf_counter()
        hop_responses: list[tuple[str, RetrievalResponse, TraceContext | None]] = []
        per_hop_top_k = max(top_k, 4) if len(sub_queries) > 1 else top_k

        for idx, sub_q in enumerate(sub_queries, start=1):
            hop_started = time.perf_counter()
            sub_resp, sub_trace = self._run_single_pipeline_query(
                sub_q,
                top_k=per_hop_top_k,
                collection=collection,
                source=source,
            )
            hop_ms = round((time.perf_counter() - hop_started) * 1000, 2)
            hop_responses.append((sub_q, sub_resp, sub_trace))
            hit_previews = [self._to_step_hit(item) for item in sub_resp.results[:3]]
            step_title = (
                f"子检索 {idx}/{len(sub_queries)}：召回 {len(sub_resp.results)} 段"
                if len(sub_queries) > 1
                else f"首轮混合检索：召回 {len(sub_resp.results)} 段"
            )
            step_summary = (
                f"命中 {len({h.source_name for h in hit_previews})} 份文档"
                if sub_resp.answerable and hit_previews
                else f"未达可答门槛（{sub_resp.no_answer_reason or 'no_hits'}）"
            )
            emit_step(
                AgentStepRecord(
                    step_index=len(steps) + 1,
                    action="subquery_search",
                    tool="query_knowledge_hub",
                    title=step_title,
                    status="done" if sub_resp.answerable else "skipped",
                    elapsed_ms=hop_ms,
                    summary=step_summary,
                    input={
                        "query": sub_q,
                        "top_k": per_hop_top_k,
                        "collection": collection,
                    },
                    output={
                        "answerable": sub_resp.answerable,
                        "result_count": len(sub_resp.results),
                        "no_answer_reason": sub_resp.no_answer_reason,
                    },
                    hits=hit_previews,
                )
            )

        # Also run whole-query baseline if decomposed and all sub-queries missed (guards over-split)
        answerable_hops = [(q, r, t) for q, r, t in hop_responses if r.answerable and r.results]
        if len(sub_queries) > 1 and not answerable_hops:
            fallback_started = time.perf_counter()
            whole_resp, whole_trace = self._run_single_pipeline_query(
                cleaned_query,
                top_k=top_k,
                collection=collection,
                source=source,
            )
            fallback_ms = round((time.perf_counter() - fallback_started) * 1000, 2)
            hop_responses.append((cleaned_query, whole_resp, whole_trace))
            if whole_resp.answerable and whole_resp.results:
                answerable_hops.append((cleaned_query, whole_resp, whole_trace))
                emit_step(
                    AgentStepRecord(
                        step_index=len(steps) + 1,
                        action="fallback_search",
                        tool="query_knowledge_hub",
                        title=f"整句回退检索：召回 {len(whole_resp.results)} 段",
                        status="done",
                        elapsed_ms=fallback_ms,
                        summary="子问题未命中，改用完整问句成功补回候选",
                        input={"query": cleaned_query, "top_k": top_k, "collection": collection},
                        output={
                            "answerable": True,
                            "result_count": len(whole_resp.results),
                        },
                        hits=[self._to_step_hit(item) for item in whole_resp.results[:3]],
                    )
                )

        search_total_ms = round((time.perf_counter() - search_started) * 1000, 2)
        merged_results = _fuse_hop_results(
            [resp.results for _, resp, _ in answerable_hops],
            top_k=top_k,
        )
        # Collect best dense/sparse ranks per chunk across hops for Trace rank-flow view
        hop_rank_lookup: dict[str, dict[str, int | None]] = {}
        for _, _, sub_trace in hop_responses:
            if sub_trace is None:
                continue
            f_stage = next((s for s in sub_trace.stages if s.stage == "fusion"), None)
            if f_stage is None:
                continue
            raw_ranks = f_stage.details.get("candidate_rankings") or f_stage.details.get("rankings")
            if not isinstance(raw_ranks, list):
                continue
            for entry in raw_ranks:
                if not isinstance(entry, dict):
                    continue
                cid = entry.get("chunk_id")
                if not isinstance(cid, str):
                    continue
                d_rank = entry.get("dense_rank")
                s_rank = entry.get("sparse_rank")
                slot = hop_rank_lookup.setdefault(cid, {"dense_rank": None, "sparse_rank": None})
                if isinstance(d_rank, int) and (
                    slot["dense_rank"] is None or d_rank < slot["dense_rank"]
                ):
                    slot["dense_rank"] = d_rank
                if isinstance(s_rank, int) and (
                    slot["sparse_rank"] is None or s_rank < slot["sparse_rank"]
                ):
                    slot["sparse_rank"] = s_rank

        agent_candidate_rankings = [
            {
                "chunk_id": item.chunk_id,
                "dense_rank": hop_rank_lookup.get(item.chunk_id, {}).get("dense_rank"),
                "sparse_rank": hop_rank_lookup.get(item.chunk_id, {}).get("sparse_rank"),
                "fusion_rank": rank_idx,
            }
            for rank_idx, item in enumerate(merged_results, start=1)
        ]
        emit_stage(
            "agent_search",
            method="multi_hop_rrf",
            elapsed_ms=search_total_ms,
            details={
                "hop_count": len(hop_responses),
                "answerable_hops": len(answerable_hops),
                "merged_count": len(merged_results),
                "candidate_rankings": agent_candidate_rankings,
            },
        )

        # Propagate rerank telemetry from last sub-trace so Trace views stay informative
        last_sub_trace = next((t for _, _, t in reversed(hop_responses) if t is not None), None)
        if last_sub_trace is not None:
            rerank_stage = next((s for s in last_sub_trace.stages if s.stage == "rerank"), None)
            if rerank_stage is not None:
                emit_stage(
                    "rerank",
                    method=rerank_stage.method,
                    elapsed_ms=rerank_stage.elapsed_ms,
                    details=dict(rerank_stage.details),
                    error=rerank_stage.error,
                )

        # ------------------------------------------------------------------
        # Early exit on no-answer (never expand context on unanswerable queries)
        # ------------------------------------------------------------------
        if not answerable_hops or not merged_results:
            primary_resp = hop_responses[0][1]
            no_answer_reason = primary_resp.no_answer_reason or "low_score"
            no_answer_details = _extract_no_answer_details(
                hop_responses[0][2],
                reason=no_answer_reason,
                pipeline=self.pipeline,
            )
            emit_stage(
                "no_answer",
                method="thresholds",
                elapsed_ms=0.0,
                details=no_answer_details,
            )
            response = RetrievalResponse(
                query=cleaned_query,
                answerable=False,
                results=[],
                citations=[],
                no_answer_reason=no_answer_reason,
                answer=None,
            )
            self._finish_trace(trace)
            return AgenticRetrievalResult(
                response=response,
                steps=steps,
                verification=None,
                answer_source=None,
                planner=planner_kind,
                sub_queries=sub_queries,
                trace=trace,
            )

        # ------------------------------------------------------------------
        # Step 3: Adaptive Context Expansion via get_chunk_context (window=1)
        # ------------------------------------------------------------------
        expanded_results = list(merged_results)
        if effective_max_steps >= 3 and merged_results:
            expand_started = time.perf_counter()
            promoted, inspected_seeds = self._expand_adjacent_context(
                query=cleaned_query,
                current_results=merged_results,
                top_k=top_k,
            )
            expand_ms = round((time.perf_counter() - expand_started) * 1000, 2)
            if inspected_seeds:
                expanded_results = _merge_promoted_neighbors(
                    merged_results,
                    promoted,
                    top_k=top_k,
                    protected_prefix=max(2, min(len(answerable_hops), top_k - 1)),
                )
                expand_hits = [self._to_step_hit(item) for item in promoted[:3]]
                emit_step(
                    AgentStepRecord(
                        step_index=len(steps) + 1,
                        action="expand_context",
                        tool="get_chunk_context",
                        title=(
                            f"上下文扩窗：补全 {len(promoted)} 段相邻页证据"
                            if promoted
                            else "上下文扩窗：检视相邻分块，主证据已完整"
                        ),
                        status="done" if promoted else "skipped",
                        elapsed_ms=expand_ms,
                        summary=(
                            f"围绕 {len(inspected_seeds)} 个核心命中向前后各扩 1 块，"
                            f"纳入 {len(promoted)} 段新增关键词上下文"
                            if promoted
                            else (
                                f"已检查 {len(inspected_seeds)} 个命中块的相邻上下文，"
                                "未发现更高价值补充"
                            )
                        ),
                        input={
                            "seed_chunk_ids": inspected_seeds,
                            "window": 1,
                        },
                        output={
                            "inspected_count": len(inspected_seeds),
                            "promoted_count": len(promoted),
                            "promoted_chunk_ids": [item.chunk_id for item in promoted],
                        },
                        hits=expand_hits,
                    )
                )
                emit_stage(
                    "agent_expand",
                    method="get_chunk_context",
                    elapsed_ms=expand_ms,
                    details={
                        "inspected_count": len(inspected_seeds),
                        "promoted_count": len(promoted),
                    },
                )

        # ------------------------------------------------------------------
        # Step 4 (optional when max_steps >= 4): Gap-fill search for uncovered query terms
        # ------------------------------------------------------------------
        final_results = list(expanded_results)
        if effective_max_steps >= 4:
            missing_terms = _uncovered_query_terms(cleaned_query, final_results)
            if len(missing_terms) >= 3:
                gap_started = time.perf_counter()
                gap_query = " ".join(missing_terms[:10])
                gap_resp, _ = self._run_single_pipeline_query(
                    gap_query,
                    top_k=min(top_k, 3),
                    collection=collection,
                    source=source,
                )
                gap_ms = round((time.perf_counter() - gap_started) * 1000, 2)
                novel_gap_hits = [
                    item
                    for item in gap_resp.results
                    if item.chunk_id not in {r.chunk_id for r in final_results}
                ]
                if gap_resp.answerable and novel_gap_hits:
                    final_results = _merge_promoted_neighbors(
                        final_results,
                        novel_gap_hits[:1],
                        top_k=top_k,
                        protected_prefix=min(max(2, len(answerable_hops)), top_k - 1),
                    )
                emit_step(
                    AgentStepRecord(
                        step_index=len(steps) + 1,
                        action="gap_fill_search",
                        tool="query_knowledge_hub",
                        title=(
                            f"缺口补检：补回 {min(len(novel_gap_hits), 1)} 段遗漏证据"
                            if gap_resp.answerable and novel_gap_hits
                            else "缺口补检：未发现额外高置信补充"
                        ),
                        status="done" if gap_resp.answerable and novel_gap_hits else "skipped",
                        elapsed_ms=gap_ms,
                        summary=f"针对未覆盖词条「{gap_query[:36]}」执行定向补检",
                        input={"gap_query": gap_query, "missing_term_count": len(missing_terms)},
                        output={
                            "answerable": gap_resp.answerable,
                            "novel_count": len(novel_gap_hits),
                        },
                        hits=[self._to_step_hit(item) for item in novel_gap_hits[:2]],
                    )
                )

        citations = (
            _citations_from_results(final_results) if self.pipeline.citation_required else []
        )
        best_dense = max(
            (r.dense_score for r in final_results if r.dense_score is not None),
            default=None,
        )
        best_rerank = max(
            (r.rerank_score for r in final_results if r.rerank_score is not None),
            default=None,
        )
        emit_stage(
            "no_answer",
            method="thresholds",
            elapsed_ms=0.0,
            details={
                "answerable": True,
                "reason": None,
                "min_score": self.pipeline.min_score,
                "confidence_score": best_dense,
                "score_source": "dense",
                "min_rerank_score": self.pipeline.min_rerank_score,
                "rerank_confidence_score": best_rerank,
                "min_sources": self.pipeline.min_sources,
                "citation_required": self.pipeline.citation_required,
                "agentic_mode": True,
            },
        )

        # ------------------------------------------------------------------
        # Answer Synthesis (LLM if enabled, otherwise deterministic offline summary)
        # ------------------------------------------------------------------
        answer_text: str | None = None
        answer_source: str | None = None
        if self.pipeline.enable_answer_synthesis and self.pipeline.llm is not None:
            synth_started = time.perf_counter()
            answer_text = self._synthesize_llm_answer(cleaned_query, final_results)
            synth_ms = round((time.perf_counter() - synth_started) * 1000, 2)
            emit_stage(
                "answer_synthesis",
                method=self.pipeline.llm.__class__.__name__,
                elapsed_ms=synth_ms,
                details={"generated": answer_text is not None, "agentic_mode": True},
            )
            if answer_text:
                answer_source = "llm"

        if answer_text is None and include_extractive_summary:
            answer_text = build_extractive_summary(
                cleaned_query,
                final_results,
                citations,
                max_sentences=4,
                sub_queries=sub_queries,
            )
            if answer_text:
                answer_source = "extractive"

        # ------------------------------------------------------------------
        # Sentence-level Claim Verification
        # ------------------------------------------------------------------
        verification: ClaimVerificationReport | None = None
        if verify_claims and answer_text:
            verification = verify_answer_claims(
                answer_text,
                final_results,
                citations,
                answer_source=answer_source or "extractive",
            )
            emit_step(
                AgentStepRecord(
                    step_index=len(steps) + 1,
                    action="verify_claims",
                    tool="claim_verifier",
                    title=(
                        f"句级引证核验：{verification.supported_count}/"
                        f"{verification.total_claims} 句有原文支撑"
                    ),
                    status="done",
                    elapsed_ms=verification.elapsed_ms,
                    summary=(
                        f"已验证 {verification.supported_count} 句 · "
                        f"部分支撑 {verification.weak_count} 句 · "
                        f"待核实 {verification.unsupported_count} 句"
                    ),
                    input={
                        "claim_count": verification.total_claims,
                        "answer_source": answer_source,
                    },
                    output={
                        "supported_count": verification.supported_count,
                        "weak_count": verification.weak_count,
                        "unsupported_count": verification.unsupported_count,
                        "supported_ratio": verification.supported_ratio,
                        "grounded_ratio": verification.grounded_ratio,
                    },
                )
            )
            emit_stage(
                "claim_verify",
                method=verification.method,
                elapsed_ms=verification.elapsed_ms,
                details={
                    "total_claims": verification.total_claims,
                    "supported_count": verification.supported_count,
                    "weak_count": verification.weak_count,
                    "unsupported_count": verification.unsupported_count,
                    "supported_ratio": verification.supported_ratio,
                    "grounded_ratio": verification.grounded_ratio,
                    "answer_source": answer_source,
                },
            )

        response = RetrievalResponse(
            query=cleaned_query,
            answerable=True,
            results=final_results,
            citations=citations,
            no_answer_reason=None,
            answer=answer_text,
        )
        self._finish_trace(trace)
        return AgenticRetrievalResult(
            response=response,
            steps=steps,
            verification=verification,
            answer_source=answer_source,
            planner=planner_kind,
            sub_queries=sub_queries,
            trace=trace,
        )

    def _run_single_pipeline_query(
        self,
        sub_query: str,
        *,
        top_k: int,
        collection: str | None,
        source: str | None,
    ) -> tuple[RetrievalResponse, TraceContext | None]:
        original_logger = self.pipeline.trace_logger
        original_enable_answer = self.pipeline.enable_answer_synthesis
        captured: list[TraceContext] = []

        class _MemoryTraceCapture:
            def write(self, item: TraceContext) -> None:
                captured.append(item)

        self.pipeline.trace_logger = _MemoryTraceCapture()  # type: ignore[assignment]
        self.pipeline.enable_answer_synthesis = False
        try:
            resp = self.pipeline.query(
                sub_query,
                top_k=top_k,
                collection=collection,
                source=source,
            )
        finally:
            self.pipeline.trace_logger = original_logger
            self.pipeline.enable_answer_synthesis = original_enable_answer
        return resp, (captured[-1] if captured else None)

    def _expand_adjacent_context(
        self,
        *,
        query: str,
        current_results: list[RetrievalResult],
        top_k: int,
    ) -> tuple[list[RetrievalResult], list[str]]:
        existing_ids = {item.chunk_id for item in current_results}
        uncovered = set(_uncovered_query_terms(query, current_results))
        query_terms = set(tokenize_bilingual(query))

        # Pick up to 2 distinct seed chunks to inspect neighbors (prefer top hits across docs)
        seeds: list[RetrievalResult] = []
        seen_docs: set[str] = set()
        for item in current_results:
            doc_key = str(item.metadata.get("source") or item.chunk_id.split(":")[0])
            if len(seeds) == 0 or (len(seeds) < 2 and doc_key not in seen_docs):
                seeds.append(item)
                seen_docs.add(doc_key)
        if len(seeds) < 2 and len(current_results) >= 2:
            if current_results[1].chunk_id not in {s.chunk_id for s in seeds}:
                seeds.append(current_results[1])

        inspected_seed_ids: list[str] = []
        # Only promote a neighbor into the tail of Top-K (never displacing top-2 hits)
        # when it covers genuinely missing query terms (at least 3 new terms).
        promoted_candidates: list[tuple[float, RetrievalResult]] = []

        for seed in seeds:
            needs_expand = len(uncovered) >= 2 or _looks_truncated_or_cross_page(seed)
            if not needs_expand:
                continue
            neighbor_ids = self._neighbor_chunk_ids(seed.chunk_id, window=1)
            candidate_ids = [cid for cid in neighbor_ids if cid not in existing_ids]
            if not candidate_ids:
                continue
            inspected_seed_ids.append(seed.chunk_id)
            neighbor_records = self._fetch_chunk_records(candidate_ids)
            for record in neighbor_records:
                rec_terms = set(tokenize_bilingual(record.text))
                new_uncovered_hits = len(rec_terms & uncovered)
                query_hits = len(rec_terms & query_terms)
                if new_uncovered_hits >= 2:
                    gain = (new_uncovered_hits / max(1, len(uncovered))) + 0.25 * (
                        query_hits / max(1, len(query_terms))
                    )
                    neighbor_result = RetrievalResult(
                        chunk_id=record.chunk_id,
                        text=record.text,
                        metadata={**record.metadata, "expanded_from": seed.chunk_id},
                        dense_score=seed.dense_score,
                        sparse_score=None,
                        fusion_score=round((seed.fusion_score or 0.01) * 0.92, 6),
                        rerank_score=seed.rerank_score,
                    )
                    promoted_candidates.append((gain, neighbor_result))
                    existing_ids.add(record.chunk_id)

        promoted_candidates.sort(key=lambda item: item[0], reverse=True)
        max_promote = 2 if top_k >= 5 else 1
        return [item for _, item in promoted_candidates[:max_promote]], inspected_seed_ids

    def _neighbor_chunk_ids(self, chunk_id: str, *, window: int = 1) -> list[str]:
        located = self._chunk_index_lookup.get(chunk_id)
        if located is not None:
            doc_id, idx = located
            manifest = self._manifest_by_doc_id.get(doc_id)
            if manifest is not None:
                ids = manifest.chunk_ids
                start = max(0, idx - window)
                end = min(len(ids), idx + window + 1)
                return [ids[i] for i in range(start, end) if i != idx]

        # Fallback to deterministic "<doc_id>:<index>" convention
        if ":" in chunk_id:
            prefix, raw_idx = chunk_id.rsplit(":", 1)
            if raw_idx.isdigit():
                idx = int(raw_idx)
                return [
                    f"{prefix}:{neighbor}"
                    for neighbor in range(max(0, idx - window), idx + window + 1)
                    if neighbor != idx
                ]
        return []

    def _fetch_chunk_records(self, chunk_ids: list[str]) -> list[ChunkRecord]:
        if not chunk_ids:
            return []
        records_by_id: dict[str, ChunkRecord] = {}
        vector_store = self.pipeline.dense_retriever.vector_store
        if hasattr(vector_store, "get_by_ids"):
            for rec in vector_store.get_by_ids(chunk_ids):
                records_by_id[rec.chunk_id] = rec
        missing = [cid for cid in chunk_ids if cid not in records_by_id]
        if missing:
            bm25 = self.pipeline.sparse_retriever.bm25
            if hasattr(bm25, "get_by_ids"):
                for rec in bm25.get_by_ids(missing):
                    records_by_id[rec.chunk_id] = rec
        return [records_by_id[cid] for cid in chunk_ids if cid in records_by_id]

    def _ensure_manifest_index(self) -> None:
        if self._index_manifests_loaded:
            return
        self._index_manifests_loaded = True
        manifests = self._manifests_cache
        if manifests is None and self._manifest_store is not None:
            try:
                manifests = self._manifest_store.list_all()
            except Exception:
                manifests = []
        for manifest in manifests or ():
            self._manifest_by_doc_id[manifest.document_id] = manifest
            self._manifest_by_source[manifest.source_path] = manifest
            for idx, cid in enumerate(manifest.chunk_ids):
                self._chunk_index_lookup[cid] = (manifest.document_id, idx)

    def _to_step_hit(self, result: RetrievalResult) -> AgentStepHit:
        source = str(result.metadata.get("source") or result.metadata.get("source_path") or "")
        manifest = self._manifest_by_source.get(source)
        doc_id = (
            manifest.document_id if manifest is not None else result.metadata.get("document_id")
        )
        pdf_ready = (
            manifest is not None
            and Path(manifest.source_path).suffix.lower() == ".pdf"
            and Path(manifest.source_path).is_file()
        )
        pages = _extract_result_pages(result.metadata)
        page = pages[0] if pages else None
        clean = clean_evidence_text(result.text).replace("\n", " ")
        return AgentStepHit(
            chunk_id=result.chunk_id,
            document_id=str(doc_id) if doc_id else None,
            source_name=Path(source).name if source else "unknown",
            page=page,
            pages=pages,
            score=round(result.best_score, 4) if result.best_score is not None else None,
            snippet=clean[:120] + ("…" if len(clean) > 120 else ""),
            pdf_available=pdf_ready,
        )

    def _synthesize_llm_answer(
        self,
        query: str,
        results: list[RetrievalResult],
    ) -> str | None:
        if self.pipeline.llm is None or not results:
            return None
        context_lines = []
        for idx, item in enumerate(results, start=1):
            source = Path(str(item.metadata.get("source", "unknown"))).name
            page = item.metadata.get("page", "?")
            context_lines.append(
                f"[{idx}] source={source} page={page}\n{clean_evidence_text(item.text)}"
            )
        prompt = (
            f"Question: {query}\n\n"
            f"Retrieved Context:\n" + "\n\n".join(context_lines) + "\n\n"
            "Write a clear, concise answer grounded strictly in the retrieved context, "
            "citing sources inline like [1], [2]."
        )
        try:
            generated = self.pipeline.llm.generate(
                prompt,
                system_prompt=AGENTIC_ANSWER_SYSTEM_PROMPT,
            ).strip()
            return generated or None
        except Exception:
            return None

    def _finish_trace(self, trace: TraceContext) -> None:
        trace.finish()
        if self.pipeline.trace_logger is not None:
            self.pipeline.trace_logger.write(trace)


def _fuse_hop_results(
    hop_lists: list[list[RetrievalResult]],
    *,
    top_k: int,
) -> list[RetrievalResult]:
    if not hop_lists:
        return []
    if len(hop_lists) == 1:
        return list(hop_lists[0][:top_k])

    # Order hops by their top-1 confidence so the strongest hop anchors Rank #1 (protecting MRR),
    # then round-robin across hops so every sub-query's top evidence enters Top-K.
    ordered_hops = sorted(
        (items for items in hop_lists if items),
        key=lambda items: items[0].best_score or 0.0,
        reverse=True,
    )
    merged: list[RetrievalResult] = []
    seen_ids: set[str] = set()
    max_len = max((len(items) for items in ordered_hops), default=0)
    for rank_idx in range(max_len):
        for hop_items in ordered_hops:
            if rank_idx >= len(hop_items):
                continue
            item = hop_items[rank_idx]
            if item.chunk_id in seen_ids:
                continue
            seen_ids.add(item.chunk_id)
            merged.append(item)
            if len(merged) >= top_k:
                return merged
    return merged


def _merge_promoted_neighbors(
    base_results: list[RetrievalResult],
    promoted: list[RetrievalResult],
    *,
    top_k: int,
    protected_prefix: int = 2,
) -> list[RetrievalResult]:
    if not promoted:
        return base_results[:top_k]
    keep_head = min(max(1, protected_prefix), len(base_results))
    combined: list[RetrievalResult] = list(base_results[:keep_head])
    seen = {item.chunk_id for item in combined}

    # Interleave promoted neighbors after protected top hits, then preserve remaining base hits
    tail_slots = max(0, top_k - len(combined))
    promoted_budget = min(len(promoted), max(1, tail_slots // 2) if tail_slots > 1 else tail_slots)
    added = 0
    for item in promoted:
        if added >= promoted_budget or len(combined) >= top_k:
            break
        if item.chunk_id not in seen:
            combined.append(item)
            seen.add(item.chunk_id)
            added += 1

    for item in base_results[keep_head:]:
        if len(combined) >= top_k:
            break
        if item.chunk_id not in seen:
            combined.append(item)
            seen.add(item.chunk_id)
    return combined[:top_k]


def _uncovered_query_terms(query: str, results: list[RetrievalResult]) -> list[str]:
    q_terms = tokenize_bilingual(query)
    if not q_terms:
        return []
    ev_terms: set[str] = set()
    for item in results:
        ev_terms.update(tokenize_bilingual(item.text))
    missing: list[str] = []
    seen: set[str] = set()
    for term in q_terms:
        if term not in ev_terms and term not in seen:
            seen.add(term)
            missing.append(term)
    return missing


def _looks_truncated_or_cross_page(result: RetrievalResult) -> bool:
    pages = _extract_result_pages(result.metadata)
    if len(pages) > 1:
        return True
    cleaned = clean_evidence_text(result.text)
    if not cleaned:
        return False
    if _TRUNCATED_END_RE.search(cleaned):
        return True
    if cleaned[-1] not in "。！？.!?」』\"')）":
        return True
    return False


def _extract_result_pages(metadata: dict[str, Any]) -> list[int]:
    pages: list[int] = []
    raw_pages = metadata.get("pages")
    if isinstance(raw_pages, list | tuple | set):
        for item in raw_pages:
            if isinstance(item, int) and not isinstance(item, bool) and item >= 1:
                pages.append(item)
            elif isinstance(item, str) and item.strip().isdigit() and int(item.strip()) >= 1:
                pages.append(int(item.strip()))
    single = metadata.get("page")
    if isinstance(single, int) and not isinstance(single, bool) and single >= 1:
        pages.append(single)
    elif isinstance(single, str) and single.strip().isdigit() and int(single.strip()) >= 1:
        pages.append(int(single.strip()))
    return sorted(set(pages))


def _citations_from_results(results: list[RetrievalResult]) -> list[Citation]:
    citations: list[Citation] = []
    for result in results:
        image_captions = normalize_image_captions(result.metadata.get("image_captions"))
        citations.append(
            Citation(
                source=str(result.metadata.get("source", "unknown")),
                chunk_id=result.chunk_id,
                page=result.metadata.get("page"),
                score=result.best_score,
                snippet=result.text[:160],
                image_captions=image_captions,
            )
        )
    return citations


def _extract_no_answer_details(
    sub_trace: TraceContext | None,
    *,
    reason: str,
    pipeline: RetrievalPipeline,
) -> dict[str, Any]:
    if sub_trace is not None:
        stage = next((s for s in sub_trace.stages if s.stage == "no_answer"), None)
        if stage is not None:
            return {**stage.details, "agentic_mode": True}
    return {
        "answerable": False,
        "reason": reason,
        "min_score": pipeline.min_score,
        "confidence_score": None,
        "score_source": "dense",
        "min_rerank_score": pipeline.min_rerank_score,
        "rerank_confidence_score": None,
        "min_sources": pipeline.min_sources,
        "citation_required": pipeline.citation_required,
        "agentic_mode": True,
    }


def _dedupe_queries(items: Sequence[str], *, max_items: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = item.strip()
        key = clean.casefold()
        if clean and key not in seen:
            seen.add(key)
            result.append(clean)
        if len(result) >= max_items:
            break
    return result


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0
