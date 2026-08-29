# 功能：验证火山 Embedding 与视觉服务的显式、安全且默认离线的验收入口。
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from agent_mini.config import Settings

SCRIPT_PATH = Path("scripts/verify_volcengine_services.py")
PRIVATE_CAPTION = "PRIVATE_CAPTION_BODY"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_volcengine_services", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeEmbedding:
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        assert texts == ["agent-mini volcengine embedding smoke"]
        return [[0.1, 0.2, 0.3]]


class FakeVisionCaptioner:
    provider_name = "offline-volcengine-fixture"

    def caption_image(self, content: bytes, mime_type: str) -> str:
        assert content.startswith(b"\x89PNG\r\n\x1a\n")
        assert mime_type == "image/png"
        return PRIVATE_CAPTION


class FailingEmbedding:
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        del texts
        raise RuntimeError(
            "SECRET_PROVIDER_BODY Authorization Bearer embed-secret data:image/png;base64,hidden"
        )


def _configured_settings() -> Settings:
    return Settings(
        embedding_provider="volcengine",
        embedding_dimension=3,
        embedding_model="embed-endpoint",
        embedding_base_url="https://ark.cn-beijing.volces.com/api/v3",
        embedding_api_key="embed-secret",
        vision_enabled=True,
        vision_provider="volcengine",
        vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
        vision_model_id="vision-endpoint",
        vision_api_key="vision-secret",
    )


def test_verifier_reports_only_safe_dimensions_lengths_and_timings(monkeypatch, capsys) -> None:
    module = _load_script_module()
    monkeypatch.setattr(module, "create_embedding", lambda _settings: FakeEmbedding())
    monkeypatch.setattr(
        module,
        "create_vision_captioner",
        lambda _settings: FakeVisionCaptioner(),
    )

    exit_code = module.verify_volcengine_services(_configured_settings())

    output = capsys.readouterr().out
    assert exit_code == 0
    assert re.search(
        r"PASS: Embedding provider=volcengine model=embed-endpoint "
        r"host=ark\.cn-beijing\.volces\.com vector_dimension=3 elapsed_ms=\d+\.\d{3}",
        output,
    )
    assert re.search(
        r"PASS: Vision provider=volcengine model=vision-endpoint "
        r"host=ark\.cn-beijing\.volces\.com caption_chars=20 elapsed_ms=\d+\.\d{3}",
        output,
    )
    for forbidden in (
        PRIVATE_CAPTION,
        "embed-secret",
        "vision-secret",
        "Authorization",
        "base64",
    ):
        assert forbidden not in output


@pytest.mark.parametrize(
    "settings",
    [
        Settings(),
        Settings(
            embedding_provider="volcengine",
            embedding_model="embed-endpoint",
            embedding_base_url="https://ark.cn-beijing.volces.com/api/v3",
            embedding_api_key="",
            vision_enabled=True,
            vision_provider="volcengine",
            vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
            vision_model_id="vision-endpoint",
            vision_api_key="",
        ),
    ],
)
def test_verifier_skips_disabled_or_keyless_services_without_constructing_adapters(
    settings,
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module()

    def unexpected_factory(_settings):
        raise AssertionError("disabled or keyless services must not construct network adapters")

    monkeypatch.setattr(module, "create_embedding", unexpected_factory)
    monkeypatch.setattr(module, "create_vision_captioner", unexpected_factory)

    exit_code = module.verify_volcengine_services(settings)

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.count("SKIP:") == 2
    assert "PASS:" not in output
    assert "FAIL:" not in output


def test_verifier_redacts_explicit_provider_failure_and_returns_nonzero(
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module()
    monkeypatch.setattr(module, "create_embedding", lambda _settings: FailingEmbedding())
    monkeypatch.setattr(
        module,
        "create_vision_captioner",
        lambda _settings: FakeVisionCaptioner(),
    )

    exit_code = module.verify_volcengine_services(_configured_settings())

    output = capsys.readouterr().out
    assert exit_code == 1
    assert re.search(
        r"FAIL: Embedding provider=volcengine model=embed-endpoint "
        r"host=ark\.cn-beijing\.volces\.com elapsed_ms=\d+\.\d{3}",
        output,
    )
    assert "PASS: Vision" in output
    for forbidden in (
        "SECRET_PROVIDER_BODY",
        "embed-secret",
        "vision-secret",
        "Authorization",
        "base64",
        "RuntimeError",
        PRIVATE_CAPTION,
    ):
        assert forbidden not in output


def test_cli_requires_explicit_paths_and_uses_shared_env_loader(monkeypatch) -> None:
    module = _load_script_module()
    with pytest.raises(SystemExit) as missing:
        module.main([])
    assert missing.value.code == 2

    events: list[tuple[str, Path | str | None]] = []
    settings = Settings()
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
        "verify_volcengine_services",
        lambda loaded: events.append(("verify", loaded.settings_path)) or 0,
    )

    exit_code = module.main(["--settings", "explicit.yaml", "--env-file", "explicit.env"])

    assert exit_code == 0
    assert events == [
        ("env", Path("explicit.env")),
        ("settings", "explicit.yaml"),
        ("verify", None),
    ]
