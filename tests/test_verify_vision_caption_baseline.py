# 功能：验证真实视觉 Caption 基线 CLI 的显式配置、结构化输出和安全失败边界。
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from agent_mini.config import Settings

SCRIPT_PATH = Path("scripts/verify_vision_caption_baseline.py")


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_vision_caption_baseline", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeResult:
    failed = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "image_count": 9,
            "request_count": 9,
            "successful": 9,
            "failed": 0,
            "concept_coverage": 0.75,
        }


class FakeConfiguredCaptioner:
    provider_name = "fake-vision"

    def caption_image_with_usage(self, content: bytes, mime_type: str):
        del content, mime_type
        raise AssertionError("The mocked evaluator must own caption calls in this CLI test.")


def test_cli_loads_explicit_inputs_and_prints_structured_baseline(monkeypatch, capsys) -> None:
    module = _load_script_module()
    settings = Settings(vision_enabled=True, vision_provider="openai_compatible")
    captioner = FakeConfiguredCaptioner()
    extractor = object()
    events: list[tuple[str, object]] = []
    monkeypatch.setattr(
        module,
        "load_external_env_file",
        lambda path: events.append(("env", path)),
    )
    monkeypatch.setattr(
        module.Settings,
        "load",
        lambda path: events.append(("settings", path)) or settings,
    )
    monkeypatch.setattr(
        module,
        "create_vision_captioner",
        lambda loaded: events.append(("captioner", loaded)) or captioner,
    )
    monkeypatch.setattr(module, "PyMuPdfImageExtractor", lambda: extractor)

    def evaluate(**kwargs):
        events.append(("evaluate", kwargs))
        return FakeResult()

    monkeypatch.setattr(module, "evaluate_vision_caption_baseline", evaluate)

    exit_code = module.main(
        [
            "--source-dir",
            "fixtures",
            "--settings",
            "local.yaml",
            "--env-file",
            "local.env",
        ]
    )

    assert exit_code == 0
    assert json.loads(capsys.readouterr().out) == FakeResult().to_dict()
    assert events[:3] == [
        ("env", Path("local.env")),
        ("settings", "local.yaml"),
        ("captioner", settings),
    ]
    assert events[3][0] == "evaluate"
    call = events[3][1]
    assert call["source_dir"] == Path("fixtures")
    assert call["captioner"] is captioner
    assert call["extractor"] is extractor
    assert len(call["cases"]) == 9


def test_cli_redacts_unexpected_failure_and_returns_nonzero(monkeypatch, capsys) -> None:
    module = _load_script_module()
    monkeypatch.setattr(module, "load_external_env_file", lambda _path: None)

    def fail_with_secret(_path):
        raise RuntimeError("SECRET_PROVIDER_RESPONSE Authorization Bearer hidden")

    monkeypatch.setattr(module.Settings, "load", fail_with_secret)

    exit_code = module.main(
        [
            "--source-dir",
            "fixtures",
            "--settings",
            "local.yaml",
            "--env-file",
            "local.env",
        ]
    )

    output = capsys.readouterr().out
    assert exit_code == 1
    assert json.loads(output) == {
        "status": "fail",
        "reason": "vision_baseline_failed",
    }
    assert "SECRET_PROVIDER_RESPONSE" not in output
    assert "Authorization" not in output
