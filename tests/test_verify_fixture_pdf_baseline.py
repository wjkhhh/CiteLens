# 功能：验证真实 PDF 样本质量基线脚本的样本映射、隔离摄取、指标汇总和清理行为。
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_mini.config import Settings
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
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
        no_answer_min_score=0.0,
    )

    monkeypatch.setattr(module, "create_embedding", lambda _: HashEmbedding(dimension=8))
    monkeypatch.setattr(module, "create_vector_store", lambda _: vector_store)
    monkeypatch.setattr(module, "create_bm25", lambda _: bm25)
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
