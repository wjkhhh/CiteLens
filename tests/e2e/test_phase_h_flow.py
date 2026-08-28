# 功能：离线验收阶段 H 的图片说明、Dashboard、质量评估与 trace 跨模块闭环。
from __future__ import annotations

import json
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.core.types import ImageCaption
from agent_mini.dashboard.services import DashboardFactories, DashboardService
from agent_mini.dashboard.trace_reader import read_trace_jsonl
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput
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


class DeterministicAnswerLLM(BaseLLM):
    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        return "部署拓扑来自已检索的图片说明。"


class DeterministicQualityEvaluator(BaseQualityEvaluator):
    @property
    def provider_name(self) -> str:
        return "fake"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        assert value.answer == "部署拓扑来自已检索的图片说明。"
        assert value.contexts
        return {"faithfulness": 1.0, "reason": "offline_fixture"}


def test_phase_h_caption_dashboard_quality_and_trace_flow(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        no_answer_min_score=0.0,
        image_captions_include_in_retrieval=True,
    )
    factories = DashboardFactories(
        ingestion_pipeline=_create_caption_ingestion_pipeline,
        retrieval_pipeline=_create_answering_retrieval_pipeline,
        quality_evaluator=lambda _provider, _settings: DeterministicQualityEvaluator(),
    )
    service = DashboardService(settings, factories=factories)
    pdf_path = tmp_path / "phase-h-guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n% deterministic phase h fixture\n")

    ingest_result = service.ingest_pdf(pdf_path, "manuals")

    assert ingest_result.status == "ok"
    original_chunk_text = ingest_result.payload["document"]["text"]
    query_result = service.query("部署拓扑", "manuals", 1)
    query_payload = query_result.payload
    assert query_payload["answerable"] is True
    assert query_payload["results"][0]["text"] == original_chunk_text
    assert query_payload["results"][0]["metadata"]["image_captions"][0]["caption"] == ("部署拓扑")
    assert query_payload["citations"][0]["image_captions"][0]["image_id"] == "img-topology"

    golden_path = tmp_path / "phase-h-golden.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "query": "部署拓扑",
                "expected_chunk_ids": [ingest_result.payload["chunk_ids"][0]],
                "expected_sources": [str(pdf_path)],
                "expected_answerable": True,
                "collection": "manuals",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    evaluation_result = service.run_evaluation(
        golden_path,
        top_k=1,
        quality_provider="ragas",
        confirmed_external=True,
    )

    assert evaluation_result.status == "ok"
    assert evaluation_result.payload["averages"]["hit"] == 1.0
    assert evaluation_result.payload["quality"]["status"] == "ok"
    assert evaluation_result.payload["quality"]["averages"]["faithfulness"] == 1.0

    ingestion_traces = read_trace_jsonl(settings.log_dir / "ingestion_trace.jsonl")
    query_traces = read_trace_jsonl(settings.log_dir / "query_trace.jsonl")
    assert ingestion_traces.records
    assert query_traces.records
    assert ingestion_traces.invalid_lines == ()
    assert query_traces.invalid_lines == ()


def _create_caption_ingestion_pipeline(settings: Settings) -> IngestionPipeline:
    loader = PdfLoader(
        converter=lambda _path: "阶段 H 离线手册正文只介绍系统运行。",
        image_caption_extractor=lambda _path: [
            ImageCaption(
                image_id="img-topology",
                page=1,
                source_ref="page-1-image-1",
                caption="部署拓扑",
                provider="fixture",
                confidence=1.0,
            )
        ],
    )
    return IngestionPipeline(
        loader=loader,
        splitter=RecursiveSplitter(),
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        integrity_store=SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3"),
        manifest_store=create_manifest_store(settings),
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
        transaction_wal=create_ingestion_wal(settings),
        include_image_captions=settings.image_captions_include_in_retrieval,
        max_caption_chars=settings.image_caption_max_chars,
    )


def _create_answering_retrieval_pipeline(settings: Settings):
    pipeline = create_retrieval_pipeline(settings)
    pipeline.llm = DeterministicAnswerLLM()
    pipeline.enable_answer_synthesis = True
    return pipeline
