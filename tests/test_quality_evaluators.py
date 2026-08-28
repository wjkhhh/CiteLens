# 功能：验证可选生成质量评估契约、懒加载工厂和 provider 适配边界。
from __future__ import annotations

import builtins
import sys
import tomllib
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from agent_mini.config import Settings
from agent_mini.libs.evaluator import BaseQualityEvaluator, QualityEvaluationInput
from agent_mini.libs.evaluator.deepeval_quality import DeepEvalQualityEvaluator
from agent_mini.libs.evaluator.ragas_quality import RagasQualityEvaluator
from agent_mini.providers import ProviderConfigError, create_quality_evaluator


class FakeQualityEvaluator(BaseQualityEvaluator):
    @property
    def provider_name(self) -> str:
        return "fake"

    def evaluate(self, value: QualityEvaluationInput) -> dict[str, float | str]:
        assert value.contexts == ("chunk one", "chunk two")
        return {"fake_faithfulness": 0.75, "fake_reason": "grounded"}


def _valid_quality_settings() -> Settings:
    return replace(
        Settings(),
        llm_answer_enabled=True,
        llm_provider="deepseek",
        llm_base_url="https://example.test/v1",
        llm_model_id="judge-model",
        llm_api_key="secret",
        embedding_provider="dashscope",
        embedding_base_url="https://embedding.example.test/v1",
        embedding_model="embedding-model",
        embedding_api_key="embedding-secret",
    )


def test_quality_contract_preserves_ordered_inputs_and_metrics() -> None:
    value = QualityEvaluationInput(
        query="question",
        answer="answer",
        contexts=("chunk one", "chunk two"),
    )

    assert value.query == "question"
    assert value.answer == "answer"
    assert FakeQualityEvaluator().evaluate(value) == {
        "fake_faithfulness": 0.75,
        "fake_reason": "grounded",
    }


def test_none_quality_provider_is_offline_and_does_not_import_optional_packages() -> None:
    before = set(sys.modules)

    evaluator = create_quality_evaluator("none", Settings())

    assert evaluator is None
    newly_imported = set(sys.modules) - before
    assert not any(name == "ragas" or name.startswith("ragas.") for name in newly_imported)
    assert not any(name == "deepeval" or name.startswith("deepeval.") for name in newly_imported)


def test_quality_factory_rejects_unknown_provider() -> None:
    with pytest.raises(ProviderConfigError, match="Unsupported quality provider"):
        create_quality_evaluator("unknown", Settings())


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (Settings(), "answer generation"),
        (replace(_valid_quality_settings(), llm_provider="ollama"), "LLM provider"),
        (replace(_valid_quality_settings(), llm_api_key=""), "API key"),
        (replace(_valid_quality_settings(), llm_base_url=""), "base URL"),
        (replace(_valid_quality_settings(), llm_model_id=""), "model"),
    ],
)
def test_quality_factory_validates_required_llm_settings(settings: Settings, message: str) -> None:
    with pytest.raises(ProviderConfigError, match=message):
        create_quality_evaluator("ragas", settings)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (replace(_valid_quality_settings(), embedding_provider="hash"), "embedding provider"),
        (replace(_valid_quality_settings(), embedding_api_key=""), "embedding API key"),
        (replace(_valid_quality_settings(), embedding_base_url=""), "embedding base URL"),
        (replace(_valid_quality_settings(), embedding_model=""), "embedding model"),
    ],
)
def test_ragas_factory_validates_required_embedding_settings(
    settings: Settings,
    message: str,
) -> None:
    with pytest.raises(ProviderConfigError, match=message):
        create_quality_evaluator("ragas", settings)


def test_quality_factory_converts_optional_import_failure_to_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import = builtins.__import__

    def failing_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "agent_mini.libs.evaluator.ragas_quality":
            raise ImportError("ragas unavailable")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", failing_import)

    with pytest.raises(ProviderConfigError, match=r"quality-ragas"):
        create_quality_evaluator("ragas", _valid_quality_settings())


def test_quality_factory_wraps_adapter_construction_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_mini.libs.evaluator import ragas_quality

    class BrokenRagasEvaluator:
        def __init__(self, *, settings: Settings) -> None:
            raise ValueError("invalid judge configuration")

    monkeypatch.setattr(ragas_quality, "RagasQualityEvaluator", BrokenRagasEvaluator)

    with pytest.raises(ProviderConfigError, match="Could not configure quality provider 'ragas'"):
        create_quality_evaluator("ragas", _valid_quality_settings())


class FakeRagasResult:
    def __init__(self, value: float, reason: str | None = None) -> None:
        self.value = value
        self.reason = reason


class FakeRagasMetric:
    def __init__(self, result: FakeRagasResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    async def ascore(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def test_ragas_adapter_scores_ordered_contexts_and_normalizes_results() -> None:
    faithfulness = FakeRagasMetric(FakeRagasResult(0.82, "grounded"))
    relevancy = FakeRagasMetric(FakeRagasResult(0.76))
    utilization = FakeRagasMetric(FakeRagasResult(0.91, "useful"))
    evaluator = RagasQualityEvaluator(
        metrics=(
            ("faithfulness", faithfulness),
            ("response_relevancy", relevancy),
            ("context_utilization", utilization),
        )
    )
    value = QualityEvaluationInput("question", "answer", ("first", "second"))

    result = evaluator.evaluate(value)

    context_metric_call = {
        "user_input": "question",
        "response": "answer",
        "retrieved_contexts": ["first", "second"],
    }
    assert faithfulness.calls == [context_metric_call]
    assert relevancy.calls == [{"user_input": "question", "response": "answer"}]
    assert utilization.calls == [context_metric_call]
    assert result == {
        "ragas_faithfulness": 0.82,
        "ragas_faithfulness_reason": "grounded",
        "ragas_response_relevancy": 0.76,
        "ragas_context_utilization": 0.91,
        "ragas_context_utilization_reason": "useful",
    }


def test_ragas_metric_factory_supplies_openai_compatible_embeddings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_mini.libs.evaluator import ragas_quality

    captured: dict[str, object] = {"clients": []}

    class FakeAsyncOpenAI:
        def __init__(self, *, api_key: str, base_url: str) -> None:
            captured["clients"].append((api_key, base_url))

    def fake_llm_factory(model: str, *, client: object) -> object:
        captured["llm"] = (model, client)
        return "judge"

    def fake_embedding_factory(
        provider: str,
        model: str,
        *,
        client: object,
    ) -> object:
        captured["embedding"] = (provider, model, client)
        return "embeddings"

    class FakeLlmMetric:
        def __init__(self, *, llm: object) -> None:
            assert llm == "judge"

    class FakeAnswerRelevancy:
        def __init__(self, *, llm: object, embeddings: object) -> None:
            assert llm == "judge"
            assert embeddings == "embeddings"

    modules = {
        "openai": ModuleType("openai"),
        "ragas": ModuleType("ragas"),
        "ragas.llms": ModuleType("ragas.llms"),
        "ragas.embeddings": ModuleType("ragas.embeddings"),
        "ragas.embeddings.base": ModuleType("ragas.embeddings.base"),
        "ragas.metrics": ModuleType("ragas.metrics"),
        "ragas.metrics.collections": ModuleType("ragas.metrics.collections"),
    }
    modules["openai"].AsyncOpenAI = FakeAsyncOpenAI
    modules["ragas.llms"].llm_factory = fake_llm_factory
    modules["ragas.embeddings.base"].embedding_factory = fake_embedding_factory
    modules["ragas.metrics.collections"].Faithfulness = FakeLlmMetric
    modules["ragas.metrics.collections"].AnswerRelevancy = FakeAnswerRelevancy
    modules["ragas.metrics.collections"].ContextUtilization = FakeLlmMetric
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    metrics = ragas_quality._create_metrics(_valid_quality_settings())

    assert [name for name, _metric in metrics] == [
        "faithfulness",
        "response_relevancy",
        "context_utilization",
    ]
    assert captured["clients"] == [
        ("secret", "https://example.test/v1"),
        ("embedding-secret", "https://embedding.example.test/v1"),
    ]
    assert captured["embedding"][0:2] == ("openai", "embedding-model")


class FakeDeepEvalCase:
    def __init__(self, **kwargs) -> None:
        self.values = kwargs


class FakeDeepEvalMetric:
    def __init__(
        self,
        score: float,
        reason: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.score = score
        self.reason = reason
        self.error = error
        self.cases: list[FakeDeepEvalCase] = []

    def measure(self, test_case: FakeDeepEvalCase) -> None:
        self.cases.append(test_case)
        if self.error is not None:
            raise self.error


def test_deepeval_adapter_builds_one_test_case_and_measures_each_metric() -> None:
    faithfulness = FakeDeepEvalMetric(0.8, "grounded")
    answer_relevancy = FakeDeepEvalMetric(0.7)
    contextual_relevancy = FakeDeepEvalMetric(0.6, "mostly relevant")
    evaluator = DeepEvalQualityEvaluator(
        metrics=(
            ("faithfulness", faithfulness),
            ("answer_relevancy", answer_relevancy),
            ("contextual_relevancy", contextual_relevancy),
        ),
        test_case_factory=FakeDeepEvalCase,
    )
    value = QualityEvaluationInput("question", "answer", ("first", "second"))

    result = evaluator.evaluate(value)

    test_case = faithfulness.cases[0]
    assert test_case is answer_relevancy.cases[0]
    assert test_case is contextual_relevancy.cases[0]
    assert test_case.values == {
        "input": "question",
        "actual_output": "answer",
        "retrieval_context": ["first", "second"],
    }
    assert result == {
        "deepeval_faithfulness": 0.8,
        "deepeval_faithfulness_reason": "grounded",
        "deepeval_answer_relevancy": 0.7,
        "deepeval_contextual_relevancy": 0.6,
        "deepeval_contextual_relevancy_reason": "mostly relevant",
    }


def test_deepeval_adapter_does_not_hide_metric_failure() -> None:
    error = RuntimeError("judge failed")
    evaluator = DeepEvalQualityEvaluator(
        metrics=(("faithfulness", FakeDeepEvalMetric(0.0, error=error)),),
        test_case_factory=FakeDeepEvalCase,
    )

    with pytest.raises(RuntimeError, match="judge failed"):
        evaluator.evaluate(QualityEvaluationInput("q", "a", ("c",)))


def test_quality_dependency_extras_are_independent_and_bounded() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"]["optional-dependencies"]

    assert extras["quality-ragas"] == ["ragas>=0.4,<0.5"]
    assert extras["quality-deepeval"] == ["deepeval>=4,<5"]
