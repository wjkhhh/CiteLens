# 功能：通过 Ragas 0.4 collections API 评估生成答案的忠实度、相关性和上下文利用率。
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from agent_mini.config import Settings
from agent_mini.libs.evaluator.quality import BaseQualityEvaluator, QualityEvaluationInput

MetricEntry = tuple[str, Any]
AsyncRunner = Callable[[Awaitable[list[tuple[str, object]]]], list[tuple[str, object]]]


class RagasQualityEvaluator(BaseQualityEvaluator):
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        metrics: Sequence[MetricEntry] | None = None,
        async_runner: AsyncRunner | None = None,
    ) -> None:
        if metrics is None:
            if settings is None:
                raise ValueError("Ragas settings are required when metrics are not injected.")
            metrics = _create_metrics(settings)
        self._metrics = tuple(metrics)
        self._async_runner = async_runner or _run_coroutine

    @property
    def provider_name(self) -> str:
        return "ragas"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        raw_results = self._async_runner(self._score_all(value))
        result: dict[str, float | str] = {}
        for name, score in raw_results:
            result[f"ragas_{name}"] = float(score.value)
            reason = str(getattr(score, "reason", "") or "").strip()
            if reason:
                result[f"ragas_{name}_reason"] = reason
        return result

    async def _score_all(self, value: QualityEvaluationInput) -> list[tuple[str, object]]:
        common_arguments = {
            "user_input": value.query,
            "response": value.answer,
        }
        results: list[tuple[str, object]] = []
        for name, metric in self._metrics:
            arguments = dict(common_arguments)
            if name != "response_relevancy":
                arguments["retrieved_contexts"] = list(value.contexts)
            results.append((name, await metric.ascore(**arguments)))
        return results


def _create_metrics(settings: Settings) -> tuple[MetricEntry, ...]:
    from openai import AsyncOpenAI
    from ragas.embeddings.base import embedding_factory
    from ragas.llms import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, ContextUtilization, Faithfulness

    judge_client = AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url)
    judge = llm_factory(settings.llm_model_id, client=judge_client)
    embedding_client = AsyncOpenAI(
        api_key=settings.embedding_api_key,
        base_url=settings.embedding_base_url,
    )
    embeddings = embedding_factory(
        "openai",
        settings.embedding_model,
        client=embedding_client,
    )
    return (
        ("faithfulness", Faithfulness(llm=judge)),
        ("response_relevancy", AnswerRelevancy(llm=judge, embeddings=embeddings)),
        ("context_utilization", ContextUtilization(llm=judge)),
    )


def _run_coroutine(
    awaitable: Awaitable[list[tuple[str, object]]],
) -> list[tuple[str, object]]:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    close = getattr(awaitable, "close", None)
    if callable(close):
        close()
    raise RuntimeError("Ragas synchronous evaluation cannot run inside an active event loop.")
