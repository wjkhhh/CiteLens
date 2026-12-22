# 功能：验证可插拔接口、默认重排器、轻量评估器和递归切分器契约。
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class LibInterfaceTests(unittest.TestCase):
    def test_none_reranker_preserves_candidate_order(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.reranker import NoneReranker

        candidates = [
            RetrievalResult(chunk_id="a", text="A", metadata={}, fusion_score=0.4),
            RetrievalResult(chunk_id="b", text="B", metadata={}, fusion_score=0.3),
        ]

        reranked = NoneReranker().rerank("query", candidates)

        self.assertEqual([item.chunk_id for item in reranked], ["a", "b"])
        self.assertIsNot(reranked, candidates)

    def test_lightweight_evaluator_reports_retrieval_metrics(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(chunk_id="wrong", text="", metadata={}, fusion_score=0.8),
            RetrievalResult(chunk_id="expected", text="", metadata={}, fusion_score=0.7),
        ]

        metrics = LightweightEvaluator().evaluate(
            query="question",
            results=results,
            expected_chunk_ids=["expected"],
            expected_answerable=True,
            answered=True,
        )

        self.assertEqual(metrics["hit"], 1.0)
        self.assertEqual(metrics["rank"], 2)
        self.assertEqual(metrics["mrr"], 0.5)
        self.assertEqual(metrics["no_answer_correct"], 1.0)
        self.assertTrue(metrics["expected_answerable"])
        self.assertTrue(metrics["answered"])
        self.assertEqual(metrics["top_source"], "")

    def test_lightweight_evaluator_uses_sources_when_chunk_ids_are_not_stable(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(
                chunk_id="unrelated",
                text="",
                metadata={"source": "other.pdf"},
                fusion_score=0.8,
            ),
            RetrievalResult(
                chunk_id="runtime-generated-id",
                text="",
                metadata={"source": "expected.pdf"},
                fusion_score=0.7,
            ),
        ]

        metrics = LightweightEvaluator().evaluate(
            query="question",
            results=results,
            expected_sources=["expected.pdf"],
        )

        self.assertEqual(metrics["hit"], 1.0)
        self.assertEqual(metrics["rank"], 2)
        self.assertEqual(metrics["mrr"], 0.5)
        self.assertEqual(metrics["source_coverage"], 1.0)
        self.assertEqual(metrics["top_source"], "other.pdf")
        self.assertNotIn("evidence_text_recall", metrics)

    def test_lightweight_evaluator_combines_results_for_evidence_text_recall(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(chunk_id="first", text="Revenue was $10", metadata={}),
            RetrievalResult(chunk_id="second", text="million reported elsewhere", metadata={}),
        ]

        metrics = LightweightEvaluator().evaluate(
            query="What was revenue?",
            results=results,
            expected_evidence_texts=["Revenue was $10 million in 2024."],
        )

        self.assertAlmostEqual(metrics["evidence_text_recall"], 2 / 3)

    def test_lightweight_evaluator_reports_page_hit_and_reciprocal_rank(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(chunk_id="first", text="", metadata={"page": "7"}),
            RetrievalResult(chunk_id="second", text="", metadata={"page": 5}),
        ]

        metrics = LightweightEvaluator().evaluate(
            query="Which page?",
            results=results,
            expected_pages=[5],
        )

        self.assertEqual(metrics["page_hit"], 1.0)
        self.assertEqual(metrics["page_rank"], 2)
        self.assertEqual(metrics["page_mrr"], 0.5)

    def test_lightweight_evaluator_matches_any_page_covered_by_a_chunk(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(
                chunk_id="cross-page",
                text="",
                metadata={"source": "expected.pdf", "page": "26", "pages": ["26", "27"]},
            )
        ]

        metrics = LightweightEvaluator().evaluate(
            query="Which page?",
            results=results,
            expected_sources=["expected.pdf"],
            expected_pages=[27],
        )

        self.assertEqual(metrics["page_hit"], 1.0)
        self.assertEqual(metrics["page_rank"], 1)

    def test_lightweight_evaluator_reads_page_markers_from_legacy_chunks(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(
                chunk_id="legacy-cross-page",
                text="end of page 26 <!-- page: 27 --> target evidence",
                metadata={"source": "expected.pdf", "page": "26"},
            )
        ]

        metrics = LightweightEvaluator().evaluate(
            query="Which page?",
            results=results,
            expected_sources=["expected.pdf"],
            expected_pages=[27],
        )

        self.assertEqual(metrics["page_hit"], 1.0)
        self.assertEqual(metrics["page_rank"], 1)

    def test_lightweight_evaluator_requires_source_match_for_page_metrics(self) -> None:
        from agent_mini.core.types import RetrievalResult
        from agent_mini.libs.evaluator import LightweightEvaluator

        results = [
            RetrievalResult(
                chunk_id="wrong-source",
                text="",
                metadata={"source": "other.pdf", "page": 5},
            ),
            RetrievalResult(
                chunk_id="right-source",
                text="",
                metadata={"source": "expected.pdf", "page": 5},
            ),
        ]

        metrics = LightweightEvaluator().evaluate(
            query="Which page?",
            results=results,
            expected_sources=["expected.pdf"],
            expected_pages=[5],
        )

        self.assertEqual(metrics["page_rank"], 2)
        self.assertEqual(metrics["page_mrr"], 0.5)

    def test_lightweight_evaluator_omits_page_metrics_without_expected_pages(self) -> None:
        from agent_mini.libs.evaluator import LightweightEvaluator

        metrics = LightweightEvaluator().evaluate(query="Legacy case", results=[])

        self.assertNotIn("page_hit", metrics)
        self.assertNotIn("page_rank", metrics)
        self.assertNotIn("page_mrr", metrics)

    def test_abstract_interfaces_define_expected_methods(self) -> None:
        from agent_mini.libs.embedding import BaseEmbedding
        from agent_mini.libs.llm import BaseLLM
        from agent_mini.libs.splitter import BaseSplitter
        from agent_mini.libs.vector_store import BaseVectorStore
        from agent_mini.libs.vision import BaseVisionCaptioner

        self.assertIn("generate", BaseLLM.__abstractmethods__)
        self.assertIn("embed_texts", BaseEmbedding.__abstractmethods__)
        self.assertIn("split", BaseSplitter.__abstractmethods__)
        self.assertIn("upsert", BaseVectorStore.__abstractmethods__)
        self.assertIn("query", BaseVectorStore.__abstractmethods__)
        self.assertIn("delete_by_ids", BaseVectorStore.__abstractmethods__)
        self.assertIn("delete_by_metadata", BaseVectorStore.__abstractmethods__)
        self.assertIn("caption_image", BaseVisionCaptioner.__abstractmethods__)

    def test_recursive_splitter_creates_positioned_chunks(self) -> None:
        from agent_mini.core.types import Document
        from agent_mini.libs.splitter import RecursiveSplitter

        document = Document(id="doc", source="doc.md", text="abcdef", metadata={"page": 1})

        chunks = RecursiveSplitter(chunk_size=3, chunk_overlap=1).split(document)

        self.assertEqual([chunk.text for chunk in chunks], ["abc", "cde", "ef"])
        self.assertEqual(chunks[0].start_offset, 0)
        self.assertEqual(chunks[1].start_offset, 2)
        self.assertEqual(chunks[0].metadata["page"], 1)

    def test_recursive_splitter_records_every_page_covered_by_a_chunk(self) -> None:
        from agent_mini.core.types import Document
        from agent_mini.libs.splitter import RecursiveSplitter

        document = Document(
            id="doc",
            source="doc.pdf",
            text="<!-- page: 26 -->first<!-- page: 27 -->second",
        )

        chunks = RecursiveSplitter(chunk_size=100, chunk_overlap=0).split(document)

        self.assertEqual(chunks[0].metadata["page"], "26")
        self.assertEqual(chunks[0].metadata["pages"], ["26", "27"])

    def test_recursive_splitter_prefers_headings_sentences_and_page_boundaries(self) -> None:
        from agent_mini.core.types import Document
        from agent_mini.libs.splitter import RecursiveSplitter

        page1 = (
            "<!-- page: 1 -->\n"
            "## 第一节 检索增强生成\n"
            + "检索增强生成结合外部知识库与语言模型，有效缓解幻觉问题。" * 10
            + "\n\n"
        )
        page2 = (
            "<!-- page: 2 -->\n"
            "## 第二节 混合检索与精排\n"
            + "混合检索把向量召回与关键词召回通过倒数排名融合在一起。"
            * 10
        )
        document = Document(id="doc-zh", source="rag.pdf", text=page1 + page2)

        chunks = RecursiveSplitter(chunk_size=360, chunk_overlap=60).split(document)

        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(chunks[0].chunker_version, "recursive-structured-v2")
        # 第一块在第二页页码标记前自然结束，不把第二页标题切坏，也不跨页污染页码
        self.assertEqual(chunks[0].metadata["page"], "1")
        self.assertEqual(chunks[0].metadata["pages"], ["1"])
        self.assertTrue(chunks[1].text.startswith("<!-- page: 2 -->"))
        self.assertEqual(chunks[1].metadata["page"], "2")
        # 每块文本必须与精确字符偏移严格一致
        for chunk in chunks:
            self.assertEqual(chunk.text, document.text[chunk.start_offset : chunk.end_offset])


if __name__ == "__main__":
    unittest.main()
