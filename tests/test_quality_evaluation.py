# 功能：验证 golden 质量评估编排的成功、跳过、逐例失败和默认兼容输出。
from __future__ import annotations

from agent_mini.core.types import RetrievalResult
from agent_mini.evaluation import GoldenCase, evaluate_golden
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput
from agent_mini.retrieval.pipeline import RetrievalResponse


class FakePipeline:
    def query(
        self,
        query: str,
        *,
        top_k: int,
        collection: str | None = None,
    ) -> RetrievalResponse:
        result = RetrievalResult(
            chunk_id=f"chunk-{query}",
            text=f"context for {query}",
            metadata={"source": f"{query}.pdf"},
            dense_score=0.9,
        )
        answer = None if query == "skip" else f"answer for {query}"
        return RetrievalResponse(
            query=query,
            answerable=True,
            answer=answer,
            results=[result],
            citations=[],
        )


class FakeQualityEvaluator(BaseQualityEvaluator):
    def __init__(self, failing_queries: set[str] | None = None) -> None:
        self.failing_queries = failing_queries or set()
        self.inputs: list[QualityEvaluationInput] = []

    @property
    def provider_name(self) -> str:
        return "fake"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        self.inputs.append(value)
        if value.query in self.failing_queries:
            raise RuntimeError("judge failed")
        score = 0.5 if value.query == "low" else 1.0
        return {"fake_faithfulness": score, "fake_reason": "checked"}


def _case(query: str) -> GoldenCase:
    return GoldenCase(
        query=query,
        expected_chunk_ids=[f"chunk-{query}"],
        expected_sources=[f"{query}.pdf"],
        expected_answerable=True,
    )


def test_default_golden_output_keeps_legacy_shape_without_quality() -> None:
    summary = evaluate_golden(pipeline=FakePipeline(), cases=[_case("ok")], top_k=1)

    assert set(summary) == {"case_count", "averages", "cases"}
    assert summary["averages"]["hit"] == 1.0
    assert summary["cases"][0]["query"] == "ok"


def test_quality_evaluation_is_isolated_and_averages_numeric_metrics() -> None:
    evaluator = FakeQualityEvaluator()

    summary = evaluate_golden(
        pipeline=FakePipeline(),
        cases=[_case("ok"), _case("low")],
        top_k=1,
        quality_evaluator=evaluator,
    )

    assert summary["averages"]["hit"] == 1.0
    assert len(summary["cases"]) == 2
    assert summary["quality"] == {
        "provider": "fake",
        "status": "ok",
        "averages": {"fake_faithfulness": 0.75},
        "cases": [
            {
                "query": "ok",
                "status": "ok",
                "metrics": {"fake_faithfulness": 1.0, "fake_reason": "checked"},
            },
            {
                "query": "low",
                "status": "ok",
                "metrics": {"fake_faithfulness": 0.5, "fake_reason": "checked"},
            },
        ],
    }
    assert evaluator.inputs[0].contexts == ("context for ok",)


def test_answerless_case_skips_quality_but_keeps_light_metrics() -> None:
    evaluator = FakeQualityEvaluator()

    summary = evaluate_golden(
        pipeline=FakePipeline(),
        cases=[_case("skip")],
        top_k=1,
        quality_evaluator=evaluator,
    )

    assert summary["cases"][0]["hit"] == 1.0
    assert summary["quality"]["status"] == "skip"
    assert summary["quality"]["cases"] == [
        {"query": "skip", "status": "skip", "reason": "answer_not_generated"}
    ]
    assert evaluator.inputs == []


def test_quality_failure_is_per_case_and_later_cases_continue() -> None:
    evaluator = FakeQualityEvaluator({"fail"})

    summary = evaluate_golden(
        pipeline=FakePipeline(),
        cases=[_case("fail"), _case("ok")],
        top_k=1,
        quality_evaluator=evaluator,
    )

    assert summary["quality"]["status"] == "partial_error"
    assert summary["quality"]["cases"][0] == {
        "query": "fail",
        "status": "error",
        "error": "RuntimeError",
    }
    assert summary["quality"]["cases"][1]["status"] == "ok"
    assert [case["hit"] for case in summary["cases"]] == [1.0, 1.0]
