# 功能：使用指定真实 PDF 样本和真实 provider 建立可复现的文件级检索质量基线。
from __future__ import annotations

import argparse
import importlib.util
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from agent_mini.config import Settings
from agent_mini.evaluation import GoldenCase, evaluate_golden
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.manifest import JsonIndexManifestStore
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.temp_cleanup import temporary_directory_with_retry
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.reranker import BaseReranker
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.providers import (
    create_bm25,
    create_embedding,
    create_reranker,
    create_vector_store,
)
from agent_mini.retrieval.pipeline import RetrievalPipeline
from agent_mini.runtime_config import json_for_stdout

_REAL_EMBEDDING_PROVIDERS = {"dashscope", "openai_compatible", "openai-compatible"}

FIXTURE_CASE_SPECS: tuple[tuple[str | None, str, bool], ...] = (
    ("simple.pdf", "What format should the simple sample document be parsed into?", True),
    ("simple.pdf", "简单示例文档应解析成什么格式？", True),
    ("with_images.pdf", "What does the document with images contain?", True),
    ("with_images.pdf", "带图片的文档中图片后面的文字说明了什么？", True),
    ("project_overview.pdf", "How many core stages are described in the project overview?", True),
    ("project_overview.pdf", "项目概览文档介绍了几个核心处理阶段？", True),
    (
        "chinese_technical_doc.pdf",
        "What is the core attention formula described in the guide?",
        True,
    ),
    ("chinese_technical_doc.pdf", "技术指南中的注意力核心计算公式是什么？", True),
    (
        "chinese_long_doc.pdf",
        "Which technique avoids recomputing Key and Value during generation?",
        True,
    ),
    ("chinese_long_doc.pdf", "自回归生成时，KV Cache 避免重复计算什么？", True),
    (
        "chinese_table_chart_doc.pdf",
        "Which retrieval strategy has the best Precision@5 in the comparison table?",
        True,
    ),
    ("chinese_table_chart_doc.pdf", "检索策略性能对比表中，哪种方案的 Precision@5 最高？", True),
    (
        "chinese_table_chart_doc.pdf",
        "分块参数实验中，推荐的 chunk_size 和 overlap 分别是多少？",
        True,
    ),
    (
        "complex_technical_doc.pdf",
        "Why is modular architecture important for the RAG system?",
        True,
    ),
    ("complex_technical_doc.pdf", "模块化架构为什么有助于适应不断变化的需求？", True),
    (None, "Which city hosted the fictional 2030 agent-mini conference?", False),
    (None, "What is the warranty duration for agent-mini refrigerator hardware?", False),
    (None, "Which medical dosage does the knowledge hub recommend?", False),
)
FIXTURE_FILENAMES = tuple(
    dict.fromkeys(filename for filename, _, _ in FIXTURE_CASE_SPECS if filename is not None)
)


@dataclass(frozen=True)
class FixturePdfBaselineResult:
    document_count: int
    chunk_count: int
    metrics: dict[str, Any]
    answerability_metrics: dict[str, Any]
    cleanup_deleted: int
    diagnostics: list[dict[str, Any]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a real-provider retrieval baseline against fixture PDF documents."
    )
    parser.add_argument(
        "--source-dir", required=True, help="Directory containing the fixture PDFs."
    )
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument("--collection", default=None, help="Temporary logical collection.")
    parser.add_argument(
        "--top-k", type=int, default=3, help="Number of chunks to retrieve per case."
    )
    parser.add_argument(
        "--query",
        action="append",
        default=None,
        help="Run only an exact fixture query; repeatable.",
    )
    parser.add_argument(
        "--case-index",
        action="append",
        type=int,
        default=None,
        help="Run only a fixture case index; repeatable.",
    )
    return parser


def build_fixture_cases(source_dir: str | Path, *, collection: str) -> list[GoldenCase]:
    root = Path(source_dir).resolve()
    sources = {filename: root / filename for filename in FIXTURE_FILENAMES}
    missing = [path.name for path in sources.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Fixture PDF files are missing: {', '.join(sorted(missing))}")

    cases: list[GoldenCase] = []
    for filename, query, expected_answerable in FIXTURE_CASE_SPECS:
        expected_sources = [] if filename is None else [str(sources[filename])]
        cases.append(
            GoldenCase(
                query=query,
                expected_chunk_ids=[],
                expected_sources=expected_sources,
                expected_answerable=expected_answerable,
                collection=collection,
            )
        )
    return cases


def _filter_cases(
    cases: list[GoldenCase],
    queries: list[str] | None,
    case_indices: list[int] | None,
) -> list[GoldenCase]:
    if not queries and not case_indices:
        return cases
    selected_queries = set(queries or [])
    selected_indices = set(case_indices or [])
    invalid_indices = [index for index in selected_indices if index < 0 or index >= len(cases)]
    if invalid_indices:
        raise ValueError(f"Fixture case indices are out of range: {sorted(invalid_indices)}")
    selected = [
        case
        for index, case in enumerate(cases)
        if case.query in selected_queries or index in selected_indices
    ]
    if not selected:
        raise ValueError("None of the requested fixture cases were found.")
    return selected


def verify_fixture_pdf_baseline(
    settings: Settings,
    *,
    source_dir: str | Path,
    collection: str | None = None,
    top_k: int = 3,
    queries: list[str] | None = None,
    case_indices: list[int] | None = None,
) -> FixturePdfBaselineResult:
    if top_k < 1:
        raise ValueError("top_k must be positive.")

    source_root = Path(source_dir).resolve()
    collection_name = collection or f"agent-mini-fixture-baseline-{uuid4().hex[:10]}"
    cases = _filter_cases(
        build_fixture_cases(source_root, collection=collection_name), queries, case_indices
    )
    source_paths = [source_root / filename for filename in FIXTURE_FILENAMES]

    with temporary_directory_with_retry(prefix="agent-mini-fixture-baseline-") as root_path:
        local_settings = replace(
            settings,
            data_dir=root_path / "data",
            log_dir=root_path / "logs",
            llm_answer_enabled=False,
            no_answer_min_score=0.0,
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
        query_trace_path = local_settings.log_dir / "query_trace.jsonl"
        reranker = _prepare_reranker_for_baseline(create_reranker(local_settings))
        retrieval = RetrievalPipeline(
            embedding=create_embedding(local_settings),
            vector_store=vector_store,
            bm25=bm25,
            min_score=local_settings.no_answer_min_score,
            min_sources=local_settings.no_answer_min_sources,
            citation_required=local_settings.citation_required,
            candidate_multiplier=local_settings.retrieval_candidate_multiplier,
            rrf_rank_constant=local_settings.retrieval_rrf_rank_constant,
            dense_weight=local_settings.retrieval_dense_weight,
            sparse_weight=local_settings.retrieval_sparse_weight,
            reranker=reranker,
            rerank_top_m=local_settings.reranker_top_m,
            reranker_fusion_rank_weight=local_settings.reranker_fusion_rank_weight,
            rerank_timeout_seconds=local_settings.reranker_timeout_seconds,
            rerank_failure_threshold=local_settings.reranker_failure_threshold,
            rerank_cooldown_seconds=local_settings.reranker_cooldown_seconds,
            trace_logger=JsonlTraceLogger(query_trace_path),
        )
        answerability_retrieval = RetrievalPipeline(
            embedding=create_embedding(local_settings),
            vector_store=vector_store,
            bm25=bm25,
            min_score=settings.no_answer_min_score,
            min_rerank_score=settings.no_answer_min_rerank_score,
            min_sources=local_settings.no_answer_min_sources,
            citation_required=local_settings.citation_required,
            candidate_multiplier=local_settings.retrieval_candidate_multiplier,
            rrf_rank_constant=local_settings.retrieval_rrf_rank_constant,
            dense_weight=local_settings.retrieval_dense_weight,
            sparse_weight=local_settings.retrieval_sparse_weight,
            reranker=reranker,
            rerank_top_m=local_settings.reranker_top_m,
            reranker_fusion_rank_weight=local_settings.reranker_fusion_rank_weight,
            rerank_timeout_seconds=local_settings.reranker_timeout_seconds,
            rerank_failure_threshold=local_settings.reranker_failure_threshold,
            rerank_cooldown_seconds=local_settings.reranker_cooldown_seconds,
        )
        ingestion_results = []
        cleanup_deleted = 0
        try:
            for source_path in source_paths:
                ingestion_results.append(pipeline.run(source_path, collection=collection_name))
            metrics = evaluate_golden(pipeline=retrieval, cases=cases, top_k=top_k)
            ranking_details = _rankings_from_trace(query_trace_path, cases)
            answerability_metrics = evaluate_golden(
                pipeline=answerability_retrieval, cases=cases, top_k=top_k
            )
        finally:
            for source_path in source_paths:
                cleanup_deleted += vector_store.delete_by_metadata(
                    {"collection": collection_name, "source": str(source_path)}
                )

        diagnostics = _fixture_diagnostics(
            cases,
            metrics["cases"],
            answerability_metrics["cases"],
            ranking_details,
        )

        chunk_count = sum(result.vector_count for result in ingestion_results)
        if cleanup_deleted < chunk_count:
            raise RuntimeError("Fixture baseline cleanup removed fewer vectors than were written.")
        return FixturePdfBaselineResult(
            document_count=len(ingestion_results),
            chunk_count=chunk_count,
            metrics=metrics,
            answerability_metrics=answerability_metrics,
            cleanup_deleted=cleanup_deleted,
            diagnostics=diagnostics,
        )


def _fixture_diagnostics(
    cases: list[GoldenCase],
    recall_case_metrics: list[dict[str, Any]],
    answerability_case_metrics: list[dict[str, Any]],
    ranking_details: list[dict[str, list[dict[str, Any]]]],
) -> list[dict[str, Any]]:
    if (
        len(cases) != len(recall_case_metrics)
        or len(cases) != len(answerability_case_metrics)
        or len(cases) != len(ranking_details)
    ):
        raise RuntimeError("Fixture baseline case metrics do not match the input cases.")

    diagnostics: list[dict[str, Any]] = []
    for case, recall_metric, answerability_metric, trace_rankings in zip(
        cases, recall_case_metrics, answerability_case_metrics, ranking_details, strict=True
    ):
        expected_source = Path(case.expected_sources[0]).name if case.expected_sources else None
        top_source = recall_metric.get("top_source")
        diagnostics.append(
            {
                "query": case.query,
                "expected_source": expected_source,
                "expected_answerable": case.expected_answerable,
                "answered": answerability_metric.get("answered"),
                "hit": recall_metric["hit"],
                "rank": recall_metric["rank"],
                "mrr": recall_metric["mrr"],
                "result_count": recall_metric["result_count"],
                "no_answer_correct": answerability_metric.get("no_answer_correct"),
                "top_source": Path(str(top_source)).name if top_source else None,
                "top_score": recall_metric.get("top_score"),
                "confidence_score": trace_rankings["confidence_score"],
                "fusion_rankings": trace_rankings["rankings"],
                "candidate_rankings": trace_rankings["candidate_rankings"],
                "rerank_rankings": trace_rankings["rerank_rankings"],
                "rerank_fallback": trace_rankings["rerank_fallback"],
                "rerank_reason": trace_rankings["rerank_reason"],
            }
        )
    return diagnostics


def _prepare_reranker_for_baseline(reranker: BaseReranker) -> BaseReranker:
    """Wait for warmable local rerankers so the baseline measures reranking quality."""
    warm_up = getattr(reranker, "warm_up", None)
    if not callable(warm_up):
        return reranker
    state = warm_up(wait=True, retry_failed=True)
    if state != "ready":
        raise RuntimeError(f"Fixture baseline reranker warm-up ended in state {state!r}.")
    return reranker


def _rankings_from_trace(trace_path: Path, cases: list[GoldenCase]) -> list[dict[str, Any]]:
    traces = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    if len(traces) != len(cases):
        raise RuntimeError("Fixture baseline query traces do not match the input cases.")

    rankings: list[dict[str, Any]] = []
    for trace in traces:
        fusion_stage = next(
            (stage for stage in trace.get("stages", []) if stage.get("stage") == "fusion"), None
        )
        if fusion_stage is None:
            raise RuntimeError("Fixture baseline query trace is missing the fusion stage.")
        details = fusion_stage.get("details", {})
        stage_rankings = details.get("rankings")
        candidate_rankings = details.get("candidate_rankings")
        rerank_stage = next(
            (stage for stage in trace.get("stages", []) if stage.get("stage") == "rerank"), None
        )
        if rerank_stage is None:
            raise RuntimeError("Fixture baseline query trace is missing the rerank stage.")
        rerank_details = rerank_stage.get("details", {})
        rerank_rankings = rerank_details.get("rankings")
        rerank_fallback = rerank_details.get("fallback")
        rerank_reason = rerank_details.get("reason")
        if rerank_fallback is True and rerank_rankings is None:
            rerank_rankings = []
        no_answer_stage = next(
            (stage for stage in trace.get("stages", []) if stage.get("stage") == "no_answer"),
            None,
        )
        if no_answer_stage is None:
            raise RuntimeError("Fixture baseline query trace is missing the no_answer stage.")
        confidence_score = no_answer_stage.get("details", {}).get("confidence_score")
        if (
            not isinstance(stage_rankings, list)
            or not isinstance(candidate_rankings, list)
            or not isinstance(rerank_rankings, list)
            or not isinstance(rerank_fallback, bool)
            or (rerank_reason is not None and not isinstance(rerank_reason, str))
            or (
                confidence_score is not None
                and (
                    not isinstance(confidence_score, int | float)
                    or isinstance(confidence_score, bool)
                )
            )
        ):
            raise RuntimeError("Fixture baseline query trace is missing rankings.")
        rankings.append(
            {
                "rankings": stage_rankings,
                "candidate_rankings": candidate_rankings,
                "rerank_rankings": rerank_rankings,
                "rerank_fallback": rerank_fallback,
                "rerank_reason": rerank_reason,
                "confidence_score": (
                    float(confidence_score) if confidence_score is not None else None
                ),
            }
        )
    return rankings


def _skip_reason(settings: Settings) -> str | None:
    if settings.embedding_provider.lower() not in _REAL_EMBEDDING_PROVIDERS:
        return f"embedding provider is {settings.embedding_provider!r}"
    if settings.vector_store_provider.lower() != "qdrant":
        return f"vector store provider is {settings.vector_store_provider!r}"
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if importlib.util.find_spec("pymupdf") is None:
        print("SKIP: Fixture PDF baseline requires pymupdf; install agent-mini[pdf].")
        return 0
    settings = Settings.load(args.settings)
    skip_reason = _skip_reason(settings)
    if skip_reason is not None:
        print(f"SKIP: Fixture PDF baseline - {skip_reason}")
        return 0
    try:
        result = verify_fixture_pdf_baseline(
            settings,
            source_dir=args.source_dir,
            collection=args.collection,
            top_k=args.top_k,
            queries=args.query,
            case_indices=args.case_index,
        )
    except Exception as exc:
        print(f"FAIL: Fixture PDF baseline - {type(exc).__name__}: {exc}")
        return 1

    print(
        "PASS: Fixture PDF baseline - "
        f"documents={result.document_count} chunks={result.chunk_count} "
        f"cases={result.metrics['case_count']} cleanup_deleted={result.cleanup_deleted}"
    )
    print(
        json_for_stdout(
            {
                "recall": result.metrics["averages"],
                "answerability": result.answerability_metrics["averages"],
                "cases": result.diagnostics,
            },
            indent=None,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
