# 功能：验证 Cross-Encoder 显式预热命令的退出码、输出和最小依赖边界。
from __future__ import annotations

import importlib.util
from pathlib import Path

from agent_mini.config import Settings

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "warm_reranker.py"


class FakeCrossEncoderReranker:
    def __init__(self, *, state: str = "ready", error: Exception | None = None) -> None:
        self.model_name = "local-model"
        self.state = state
        self.error = error
        self.calls: list[tuple[bool, bool]] = []

    def warm_up(self, *, wait: bool, retry_failed: bool = False) -> str:
        self.calls.append((wait, retry_failed))
        if self.error is not None:
            raise self.error
        return self.state


def _load_script_module():
    spec = importlib.util.spec_from_file_location("warm_reranker", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_warm_reranker_returns_zero_and_reports_ready(monkeypatch, capsys):
    module = _load_script_module()
    reranker = FakeCrossEncoderReranker()
    monkeypatch.setattr(
        module.Settings,
        "load",
        lambda _: Settings(reranker_provider="cross_encoder"),
    )
    monkeypatch.setattr(module, "create_reranker", lambda _: reranker)
    monkeypatch.setattr(module, "CrossEncoderReranker", FakeCrossEncoderReranker)

    assert module.main([]) == 0
    assert "PASS: Reranker warm-up" in capsys.readouterr().out
    assert reranker.calls == [(True, True)]


def test_warm_reranker_rejects_non_cross_encoder_provider(monkeypatch, capsys):
    module = _load_script_module()
    monkeypatch.setattr(
        module.Settings,
        "load",
        lambda _: Settings(reranker_provider="none"),
    )

    assert module.main([]) == 2
    assert "requires providers.reranker=cross_encoder" in capsys.readouterr().out


def test_warm_reranker_returns_one_when_model_loading_fails(monkeypatch, capsys):
    module = _load_script_module()
    reranker = FakeCrossEncoderReranker(error=RuntimeError("model unavailable"))
    monkeypatch.setattr(
        module.Settings,
        "load",
        lambda _: Settings(reranker_provider="cross_encoder"),
    )
    monkeypatch.setattr(module, "create_reranker", lambda _: reranker)
    monkeypatch.setattr(module, "CrossEncoderReranker", FakeCrossEncoderReranker)

    assert module.main([]) == 1
    assert "RuntimeError: model unavailable" in capsys.readouterr().out


def test_warm_reranker_returns_one_when_warmup_finishes_failed(monkeypatch, capsys):
    module = _load_script_module()
    reranker = FakeCrossEncoderReranker(state="failed")
    monkeypatch.setattr(
        module.Settings,
        "load",
        lambda _: Settings(reranker_provider="cross_encoder"),
    )
    monkeypatch.setattr(module, "create_reranker", lambda _: reranker)
    monkeypatch.setattr(module, "CrossEncoderReranker", FakeCrossEncoderReranker)

    assert module.main([]) == 1
    assert "state=failed" in capsys.readouterr().out


def test_warm_reranker_has_no_retrieval_service_dependencies():
    source = SCRIPT_PATH.read_text(encoding="utf-8")

    assert "create_embedding" not in source
    assert "create_vector_store" not in source
    assert "create_bm25" not in source
