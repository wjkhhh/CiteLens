# 功能：验证 Agentic Multi-hop 检索编排器、子查询规划与句级引证核验的双模式行为。
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.providers.factory import (
    create_bm25,
    create_embedding,
    create_ingestion_wal,
    create_manifest_store,
    create_retrieval_pipeline,
    create_vector_store,
)
from agent_mini.retrieval.agentic import (
    AgenticRetrievalOrchestrator,
    AgentStepRecord,
    decompose_query,
)
from agent_mini.retrieval.claim_verifier import (
    build_extractive_summary,
    verify_answer_claims,
)


class _FakeLLM(BaseLLM):
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str | None]] = []

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        self.calls.append((prompt, system_prompt))
        if not self._responses:
            return ""
        return self._responses.pop(0)


def _ingest_text(settings: Settings, filename: str, text: str, collection: str = "demo") -> str:
    pdf_path = settings.data_dir / "uploads" / collection / filename
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b"%PDF-1.4\n%%EOF\n" + filename.encode("utf-8"))
    pipeline = IngestionPipeline(
        loader=PdfLoader(converter=lambda _p: text),
        splitter=RecursiveSplitter(chunk_size=260, chunk_overlap=30),
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        integrity_store=SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3"),
        manifest_store=create_manifest_store(settings),
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
        transaction_wal=create_ingestion_wal(settings),
    )
    res = pipeline.run(pdf_path, collection=collection, force=True)
    assert res.skipped is False
    assert res.chunk_ids
    return str(pdf_path)


def test_decompose_query_splits_independent_topics_and_preserves_anaphora() -> None:
    multi_q = (
        "向量检索工具 Faiss 与 Milvus 有什么区别？"
        "《Hello 算法》中开放寻址哈希表的 TOMBSTONE 懒删除机制如何工作？"
    )
    sub_queries, planner, _ = decompose_query(multi_q)
    assert planner == "deterministic"
    assert len(sub_queries) == 2
    assert "Faiss" in sub_queries[0]
    assert "TOMBSTONE" in sub_queries[1]

    # Anaphoric follow-up without an independent topic should NOT be split into noisy sub-queries.
    single_q = "黑盒无微调方法 In-Context RALM 需要选择哪两个关键参数？它们分别控制什么？"
    sub_single, _, _ = decompose_query(single_q)
    assert len(sub_single) == 1

    # Comparative pattern splits cleanly into two distinct subjects.
    comp_q = "对比 REPLUG LSR 检索器微调机制 和 Self-Instruct 数据合成流程 的核心思路"
    sub_comp, _, _ = decompose_query(comp_q)
    assert len(sub_comp) == 2


def test_decompose_query_uses_llm_when_valid_and_falls_back_on_bad_json() -> None:
    good_llm = _FakeLLM(
        [
            '{"sub_queries": ["子问题 A：Faiss 索引", "子问题 B：TOMBSTONE 懒删除"], '
            '"rationale": "双主题拆解"}'
        ]
    )
    subs, planner, rationale = decompose_query("Faiss 和 TOMBSTONE", llm=good_llm)
    assert planner == "llm"
    assert subs == ["子问题 A：Faiss 索引", "子问题 B：TOMBSTONE 懒删除"]
    assert "拆解" in rationale

    bad_llm = _FakeLLM(["not valid json at all"])
    subs_fb, planner_fb, _ = decompose_query(
        "Faiss 向量索引是什么？TOMBSTONE 懒删除怎么实现？", llm=bad_llm
    )
    assert planner_fb == "deterministic"
    assert len(subs_fb) == 2


def test_claim_verifier_grounds_supported_claims_and_flags_hallucinated_numbers() -> None:
    results = [
        {
            "chunk_id": "doc1:0",
            "text": (
                "<!-- page: 5 -->\n"
                "LLMLingua 与 FIT-RAG 可将过长 Prompt 长度压缩至原来的 50%，显著降低推理延迟。"
            ),
            "metadata": {"source": "prompt.pdf", "page": 5, "pages": [5]},
            "document_id": "doc1",
            "source_name": "prompt.pdf",
            "page": 5,
            "pages": [5],
        },
        {
            "chunk_id": "doc2:0",
            "text": (
                "<!-- page: 122 -->\n"
                "开放寻址哈希表不能直接删除元素，需要通过 TOMBSTONE 懒删除占位，"
                "避免探测链断裂。"
            ),
            "metadata": {"source": "algo.pdf", "page": 122, "pages": [122]},
            "document_id": "doc2",
            "source_name": "algo.pdf",
            "page": 122,
            "pages": [122],
        },
    ]
    citations = [
        {
            "chunk_id": "doc1:0",
            "document_id": "doc1",
            "source_name": "prompt.pdf",
            "page": 5,
            "pages": [5],
        },
        {
            "chunk_id": "doc2:0",
            "document_id": "doc2",
            "source_name": "algo.pdf",
            "page": 122,
            "pages": [122],
        },
    ]

    summary = build_extractive_summary(
        "LLMLingua 压缩率是多少？TOMBSTONE 懒删除有什么作用？",
        results,
        citations,
        sub_queries=["LLMLingua 压缩率", "TOMBSTONE 懒删除"],
    )
    assert "[1]" in summary and "[2]" in summary

    extractive_report = verify_answer_claims(
        summary, results, citations, answer_source="extractive"
    )
    assert extractive_report.total_claims >= 2
    assert extractive_report.supported_count == extractive_report.total_claims
    assert extractive_report.supported_ratio == 1.0
    assert extractive_report.claims[0].matched_page in {5, 122}
    assert extractive_report.claims[0].evidence_snippet

    mixed_llm_answer = (
        "LLMLingua 与 FIT-RAG 可以将 Prompt 长度压缩至原来的 50% [1]。"
        "该系统在 2099 年采用 HYPERION99 引擎实现了 99.8% 的火星轨道吞吐量 [1]。"
    )
    report = verify_answer_claims(mixed_llm_answer, results, citations, answer_source="llm")
    assert report.total_claims == 2
    assert report.claims[0].status == "supported"
    assert report.claims[0].matched_page == 5
    assert report.claims[1].status == "unsupported"
    assert "2099" in report.claims[1].reason or "HYPERION99" in report.claims[1].reason
    assert report.unsupported_count == 1
    assert report.supported_ratio == 0.5


def test_agentic_orchestrator_covers_cross_doc_query_expands_context_and_respects_no_answer(
    tmp_path: Path,
) -> None:
    settings = replace(Settings(), data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    src_rag = _ingest_text(
        settings,
        "rag_notes.pdf",
        (
            "Faiss 是高效的向量相似度检索库，支持 HNSW 与 IVF 索引，但本身不是完整向量数据库。\n"
            "\fMilvus、Qdrant 和 Chroma 提供完整的持久化存储、元数据过滤与集合管理能力。"
        ),
        collection="demo",
    )
    src_algo = _ingest_text(
        settings,
        "algo_notes.pdf",
        (
            "开放寻址哈希表线性探测不能直接删除元素，否则后续查找探测链会提前中断。\n"
            "\f懒删除机制使用 TOMBSTONE 墓碑标记替代空桶，"
            "既保证查找不断链，又允许新元素复用该槽位。"
        ),
        collection="demo",
    )

    pipeline = create_retrieval_pipeline(settings)
    manifest_store = create_manifest_store(settings)
    orchestrator = AgenticRetrievalOrchestrator(
        pipeline=pipeline,
        manifest_store=manifest_store,
        max_steps=3,
    )

    recorded_steps: list[AgentStepRecord] = []
    cross_doc_query = (
        "向量检索库 Faiss 与 Milvus、Qdrant 有什么区别？"
        "开放寻址哈希表的 TOMBSTONE 懒删除机制如何防止查找探测链中断？"
    )
    result = orchestrator.run(
        cross_doc_query,
        top_k=4,
        collection="demo",
        step_callback=recorded_steps.append,
    )

    assert result.response.answerable is True
    assert len(result.sub_queries) == 2
    assert result.answer_source == "extractive"
    assert result.response.answer
    assert result.verification is not None
    assert result.verification.total_claims >= 2
    assert result.verification.supported_ratio >= 0.5
    hit_sources = {str(item.metadata.get("source")) for item in result.response.results}
    assert src_rag in hit_sources
    assert src_algo in hit_sources
    step_tools = [step.tool for step in recorded_steps]
    assert "query_planner" in step_tools
    assert "query_knowledge_hub" in step_tools
    assert "claim_verifier" in step_tools

    # Unanswerable query must trigger clean no-answer without fabricating summary or verification.
    strict_settings = replace(settings, no_answer_min_score=0.95)
    strict_orchestrator = AgenticRetrievalOrchestrator(
        pipeline=create_retrieval_pipeline(strict_settings),
        manifest_store=manifest_store,
        max_steps=3,
    )
    no_ans = strict_orchestrator.run(
        "火星轨道空间站 2099 年所得税率是多少？",
        top_k=3,
        collection="demo",
    )
    assert no_ans.response.answerable is False
    assert no_ans.response.results == []
    assert no_ans.response.answer is None
    assert no_ans.verification is None
