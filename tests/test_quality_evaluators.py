# 功能：验证可选生成质量评估契约、懒加载工厂和 provider 适配边界。
from __future__ import annotations

import builtins
import sys
from dataclasses import replace

import pytest

from agent_mini.config import Settings
from agent_mini.libs.evaluator import BaseQualityEvaluator, QualityEvaluationInput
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
