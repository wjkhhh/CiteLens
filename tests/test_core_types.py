# 功能：验证核心数据类型的序列化、追踪记录和分数选择行为。
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class CoreTypeTests(unittest.TestCase):
    def test_document_chunk_and_citation_are_serializable(self) -> None:
        from agent_mini.core.types import Chunk, Citation, Document

        document = Document(
            id="doc-1",
            source="guide.pdf",
            text="# Guide\nBody",
            metadata={"page": 1},
            collection="docs",
            content_hash="abc123",
            parser_version="markitdown-v1",
        )
        chunk = Chunk(
            id="chunk-1",
            document_id=document.id,
            chunk_index=0,
            text="Body",
            metadata={"page": 1},
            start_offset=8,
            end_offset=12,
            chunker_version="recursive-v1",
        )
        citation = Citation(
            source=document.source,
            chunk_id=chunk.id,
            page=1,
            score=0.91,
            snippet="Body",
        )

        self.assertEqual(document.to_dict()["collection"], "docs")
        self.assertEqual(chunk.to_dict()["start_offset"], 8)
        self.assertEqual(citation.to_dict()["score"], 0.91)

    def test_trace_context_records_stages_and_finish_time(self) -> None:
        from agent_mini.core.types import TraceContext

        trace = TraceContext.start(trace_type="query")
        trace.record_stage(
            "dense_retrieval",
            method="fake",
            elapsed_ms=12.5,
            details={"candidate_count": 3},
        )
        trace.finish()

        payload = trace.to_dict()

        self.assertEqual(payload["trace_type"], "query")
        self.assertIsNotNone(payload["finished_at"])
        self.assertEqual(payload["stages"][0]["stage"], "dense_retrieval")
        self.assertEqual(payload["stages"][0]["details"]["candidate_count"], 3)

    def test_retrieval_result_prefers_rerank_then_fusion_score(self) -> None:
        from agent_mini.core.types import RetrievalResult

        fusion_only = RetrievalResult(chunk_id="a", text="A", metadata={}, fusion_score=0.4)
        reranked = RetrievalResult(
            chunk_id="b",
            text="B",
            metadata={},
            fusion_score=0.4,
            rerank_score=0.8,
        )

        self.assertEqual(fusion_only.best_score, 0.4)
        self.assertEqual(reranked.best_score, 0.8)


if __name__ == "__main__":
    unittest.main()
