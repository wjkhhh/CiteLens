# 功能：验证真实 PDF 样本质量基线脚本的样本映射、隔离摄取、指标汇总和清理行为。
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_mini.config import Settings
from agent_mini.core.types import RetrievalResult
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.reranker.cross_encoder import CrossEncoderReranker
from agent_mini.libs.vector_store.chroma import ChromaStore

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verify_fixture_pdf_baseline.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_fixture_pdf_baseline", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write_fixture_pdfs(root: Path, filenames: tuple[str, ...]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for filename in filenames:
        (root / filename).write_bytes(f"%PDF-1.4 fixture {filename}".encode())


def test_build_fixture_cases_resolves_runtime_source_paths(tmp_path):
    module = _load_script_module()
    source_dir = tmp_path / "sample_documents"
    _write_fixture_pdfs(source_dir, module.FIXTURE_FILENAMES)

    cases = module.build_fixture_cases(source_dir, collection="fixture-baseline")

    assert len(cases) == len(module.FIXTURE_CASE_SPECS)
    assert all(case.collection == "fixture-baseline" for case in cases)
    assert all(case.expected_chunk_ids == [] for case in cases)
    assert {Path(case.expected_sources[0]).name for case in cases if case.expected_sources} == set(
        module.FIXTURE_FILENAMES
    )
    assert sum(case.expected_answerable for case in cases) == 15
    assert sum(not case.expected_answerable for case in cases) == 3
    assert len(module.FIXTURE_FILENAMES) == 7


def test_verify_fixture_pdf_baseline_uses_isolated_components_and_cleans_vectors(
    tmp_path, monkeypatch
):
    module = _load_script_module()
    source_dir = tmp_path / "sample_documents"
    _write_fixture_pdfs(source_dir, module.FIXTURE_FILENAMES)
    vector_store = ChromaStore(tmp_path / "chroma")
    bm25 = BM25Indexer(tmp_path / "bm25")
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        embedding_provider="dashscope",
        embedding_dimension=8,
        vector_store_provider="qdrant",
        qdrant_url="http://localhost:6333",
        qdrant_collection="agent-mini-fixture-test",
        qdrant_vector_size=8,
        retrieval_candidate_multiplier=4,
        retrieval_rrf_rank_constant=30,
        retrieval_dense_weight=0.6,
        retrieval_sparse_weight=0.4,
        reranker_top_m=5,
        reranker_fusion_rank_weight=0.7,
        reranker_timeout_seconds=11,
        reranker_failure_threshold=3,
        reranker_cooldown_seconds=7,
        no_answer_min_score=0.42,
        no_answer_min_rerank_score=-2.5,
    )
    retrieval_kwargs: list[dict[str, object]] = []
    original_retrieval_pipeline = module.RetrievalPipeline

    def recording_retrieval_pipeline(**kwargs):
        retrieval_kwargs.append(kwargs)
        return original_retrieval_pipeline(**kwargs)

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(module, "create_bm25", lambda _: bm25)
    monkeypatch.setattr(module, "RetrievalPipeline", recording_retrieval_pipeline)
    original_loader = module.PdfLoader
    monkeypatch.setattr(
        module,
        "PdfLoader",
        lambda: original_loader(converter=lambda path: f"fixture document {path.stem}"),
    )

    result = module.verify_fixture_pdf_baseline(
        settings,
        source_dir=source_dir,
        collection="fixture-baseline",
        top_k=3,
    )

    assert result.document_count == len(module.FIXTURE_FILENAMES)
    assert result.chunk_count >= result.document_count
    assert result.metrics["case_count"] == len(module.FIXTURE_CASE_SPECS)
    assert result.answerability_metrics["case_count"] == len(module.FIXTURE_CASE_SPECS)
    assert retrieval_kwargs[0]["candidate_multiplier"] == 4
    assert retrieval_kwargs[0]["rrf_rank_constant"] == 30
    assert retrieval_kwargs[0]["dense_weight"] == 0.6
    assert retrieval_kwargs[0]["sparse_weight"] == 0.4
    assert retrieval_kwargs[0]["rerank_top_m"] == 5
    assert retrieval_kwargs[0]["reranker_fusion_rank_weight"] == 0.7
    assert retrieval_kwargs[0]["rerank_timeout_seconds"] == 11
    assert retrieval_kwargs[0]["rerank_failure_threshold"] == 3
    assert retrieval_kwargs[0]["rerank_cooldown_seconds"] == 7
    assert retrieval_kwargs[1]["min_score"] == 0.42
    assert retrieval_kwargs[1]["min_rerank_score"] == -2.5
    assert retrieval_kwargs[1]["candidate_multiplier"] == 4
    assert retrieval_kwargs[1]["rrf_rank_constant"] == 30
    assert retrieval_kwargs[1]["dense_weight"] == 0.6
    assert retrieval_kwargs[1]["sparse_weight"] == 0.4
    assert retrieval_kwargs[1]["reranker"] is retrieval_kwargs[0]["reranker"]
    assert retrieval_kwargs[1]["rerank_top_m"] == 5
    assert retrieval_kwargs[1]["reranker_fusion_rank_weight"] == 0.7
    assert retrieval_kwargs[1]["rerank_timeout_seconds"] == 11
    assert retrieval_kwargs[1]["rerank_failure_threshold"] == 3
    assert retrieval_kwargs[1]["rerank_cooldown_seconds"] == 7
    assert result.cleanup_deleted == result.chunk_count
    assert len(result.diagnostics) == len(module.FIXTURE_CASE_SPECS)
    assert result.diagnostics[0]["expected_source"] == "simple.pdf"
    assert result.diagnostics[0]["top_source"] in module.FIXTURE_FILENAMES
    rankings = result.diagnostics[0]["fusion_rankings"]
    assert rankings[0]["fusion_rank"] == 1
    assert {"chunk_id", "dense_rank", "sparse_rank", "fusion_rank"} <= rankings[0].keys()
    candidate_rankings = result.diagnostics[0]["candidate_rankings"]
    assert len(candidate_rankings) >= len(rankings)
    assert {item["chunk_id"] for item in rankings} <= {
        item["chunk_id"] for item in candidate_rankings
    }
    assert result.diagnostics[0]["rerank_fallback"] is False
    assert result.diagnostics[0]["rerank_rankings"][0]["rerank_rank"] == 1
    assert result.diagnostics[-1]["expected_source"] is None
    assert result.diagnostics[-1]["expected_answerable"] is False
    assert vector_store.query([0.0] * 8, top_k=20, filters={"collection": "fixture-baseline"}) == []


def test_filter_cases_selects_exact_queries_and_rejects_unknown_query():
    module = _load_script_module()
    selected = module._filter_cases(
        [
            module.GoldenCase(
                query="first",
                expected_chunk_ids=[],
                expected_sources=[],
                expected_answerable=False,
                collection="fixture",
            ),
            module.GoldenCase(
                query="second",
                expected_chunk_ids=[],
                expected_sources=[],
                expected_answerable=False,
                collection="fixture",
            ),
        ],
        ["second"],
        None,
    )

    assert [case.query for case in selected] == ["second"]
    with pytest.raises(ValueError, match="requested fixture cases"):
        module._filter_cases(selected, ["missing"], None)


def test_filter_cases_selects_indices_and_rejects_out_of_range_index():
    module = _load_script_module()
    cases = [
        module.GoldenCase(
            query="first", expected_chunk_ids=[], expected_sources=[], expected_answerable=False
        ),
        module.GoldenCase(
            query="second", expected_chunk_ids=[], expected_sources=[], expected_answerable=False
        ),
    ]

    assert [case.query for case in module._filter_cases(cases, None, [1])] == ["second"]
    with pytest.raises(ValueError, match="out of range"):
        module._filter_cases(cases, None, [2])


def test_rankings_from_trace_exposes_dense_confidence_score(tmp_path):
    """遗漏 no_answer 阶段的 Dense 分数时，阈值校准会失去直接证据。"""
    module = _load_script_module()
    trace_path = tmp_path / "query_trace.jsonl"
    trace_path.write_text(
        json.dumps(
            {
                "stages": [
                    {
                        "stage": "fusion",
                        "details": {"rankings": [], "candidate_rankings": []},
                    },
                    {
                        "stage": "rerank",
                        "details": {"rankings": [], "fallback": False},
                    },
                    {
                        "stage": "no_answer",
                        "details": {
                            "confidence_score": 0.731,
                            "score_source": "dense",
                        },
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cases = [
        module.GoldenCase(
            query="calibration query",
            expected_chunk_ids=[],
            expected_sources=[],
            expected_answerable=False,
        )
    ]

    rankings = module._rankings_from_trace(trace_path, cases)

    assert rankings[0]["confidence_score"] == pytest.approx(0.731)


def test_prepare_reranker_for_baseline_waits_until_cross_encoder_is_ready():
    """基线若不等待预热，首批查询只会测到 warming_up 的 RRF 回退。"""
    module = _load_script_module()

    class StaticModel:
        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [float(index) for index, _pair in enumerate(pairs)]

    reranker = CrossEncoderReranker(
        model_name="calibration-model",
        loader=lambda _name, _length: StaticModel(),
    )

    prepared = module._prepare_reranker_for_baseline(reranker)
    reranked = prepared.rerank(
        "query",
        [
            RetrievalResult(chunk_id="first", text="first", fusion_score=0.2),
            RetrievalResult(chunk_id="second", text="second", fusion_score=0.1),
        ],
    )

    assert reranker.warmup_state == "ready"
    assert [item.chunk_id for item in reranked] == ["second", "first"]


def test_rankings_from_trace_accepts_fallback_without_rerank_rankings(tmp_path):
    """预热或模型异常回退没有 rankings 时，基线应保留 fallback 诊断而不是崩溃。"""
    module = _load_script_module()
    trace_path = tmp_path / "query_trace.jsonl"
    trace_path.write_text(
        json.dumps(
            {
                "stages": [
                    {
                        "stage": "fusion",
                        "details": {"rankings": [], "candidate_rankings": []},
                    },
                    {
                        "stage": "rerank",
                        "details": {"fallback": True, "reason": "warming_up"},
                    },
                    {
                        "stage": "no_answer",
                        "details": {"confidence_score": 0.5, "score_source": "dense"},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    cases = [
        module.GoldenCase(
            query="fallback query",
            expected_chunk_ids=[],
            expected_sources=[],
            expected_answerable=True,
        )
    ]

    rankings = module._rankings_from_trace(trace_path, cases)

    assert rankings[0]["rerank_fallback"] is True
    assert rankings[0]["rerank_rankings"] == []
    assert rankings[0]["rerank_reason"] == "warming_up"


def test_main_forwards_case_indices_to_the_baseline(monkeypatch, tmp_path):
    module = _load_script_module()
    captured: dict[str, object] = {}
    args = SimpleNamespace(
        settings=None,
        source_dir=tmp_path,
        collection=None,
        top_k=3,
        query=None,
        case_index=[10],
    )
    result = SimpleNamespace(
        document_count=0,
        chunk_count=0,
        cleanup_deleted=0,
        metrics={"case_count": 1, "averages": {}},
        answerability_metrics={"averages": {}},
        diagnostics=[],
    )

    monkeypatch.setattr(module, "build_parser", lambda: SimpleNamespace(parse_args=lambda _: args))
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(module.Settings, "load", lambda _: Settings())
    monkeypatch.setattr(module, "_skip_reason", lambda _: None)
    monkeypatch.setattr(
        module,
        "verify_fixture_pdf_baseline",
        lambda settings, **kwargs: captured.update(kwargs) or result,
    )

    assert module.main([]) == 0
    assert captured["case_indices"] == [10]
