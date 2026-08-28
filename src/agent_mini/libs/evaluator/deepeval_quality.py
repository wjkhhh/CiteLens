# 功能：通过 DeepEval 4 评估生成答案的忠实度、答案相关性和上下文相关性。
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agent_mini.config import Settings
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM

MetricEntry = tuple[str, Any]


class DeepEvalQualityEvaluator(BaseQualityEvaluator):
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        metrics: Sequence[MetricEntry] | None = None,
        test_case_factory: Callable[..., Any] | None = None,
    ) -> None:
        if metrics is None or test_case_factory is None:
            if settings is None:
                raise ValueError(
                    "DeepEval settings are required when dependencies are not injected."
                )
            created_metrics, created_factory = _create_dependencies(settings)
            metrics = metrics or created_metrics
            test_case_factory = test_case_factory or created_factory
        self._metrics = tuple(metrics)
        self._test_case_factory = test_case_factory

    @property
    def provider_name(self) -> str:
        return "deepeval"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        test_case = self._test_case_factory(
            input=value.query,
            actual_output=value.answer,
            retrieval_context=list(value.contexts),
        )
        result: dict[str, float | str] = {}
        for name, metric in self._metrics:
            metric.measure(test_case)
            result[f"deepeval_{name}"] = float(metric.score)
            reason = str(getattr(metric, "reason", "") or "").strip()
            if reason:
                result[f"deepeval_{name}_reason"] = reason
        return result


def _create_dependencies(
    settings: Settings,
) -> tuple[tuple[MetricEntry, ...], Callable[..., Any]]:
    from deepeval.metrics import (
        AnswerRelevancyMetric,
        ContextualRelevancyMetric,
        FaithfulnessMetric,
    )
    from deepeval.models.base_model import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase

    delegate = OpenAICompatibleLLM(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model_id,
        timeout=settings.llm_timeout,
    )

    class ProjectOpenAICompatibleJudge(DeepEvalBaseLLM):
        def load_model(self) -> OpenAICompatibleLLM:
            return delegate

        def generate(self, prompt: str, schema: Any | None = None) -> Any:
            output = delegate.generate(prompt)
            return _parse_schema(output, schema)

        async def a_generate(self, prompt: str, schema: Any | None = None) -> Any:
            return self.generate(prompt, schema)

        def get_model_name(self) -> str:
            return delegate.model_name

    judge = ProjectOpenAICompatibleJudge()
    metrics: tuple[MetricEntry, ...] = (
        ("faithfulness", FaithfulnessMetric(model=judge, async_mode=False)),
        ("answer_relevancy", AnswerRelevancyMetric(model=judge, async_mode=False)),
        (
            "contextual_relevancy",
            ContextualRelevancyMetric(model=judge, async_mode=False),
        ),
    )
    return metrics, LLMTestCase


def _parse_schema(output: str, schema: Any | None) -> Any:
    if schema is None:
        return output
    if hasattr(schema, "model_validate_json"):
        return schema.model_validate_json(output)
    if hasattr(schema, "parse_raw"):
        return schema.parse_raw(output)
    raise TypeError("DeepEval response schema cannot parse JSON output.")
