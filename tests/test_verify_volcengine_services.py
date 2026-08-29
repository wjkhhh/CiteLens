# 功能：验证火山 Embedding 与视觉服务的显式、安全且默认离线的验收入口。
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from agent_mini.config import Settings
from agent_mini.external_config import ALLOWED_EXTERNAL_ENV_KEYS

SCRIPT_PATH = Path("scripts/verify_volcengine_services.py")
ROOT = Path(__file__).resolve().parents[1]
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


@pytest.mark.parametrize("provider", ["", "none", "unsupported"])
def test_verifier_fails_enabled_unsupported_vision_without_constructing_adapter(
    provider,
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module()

    def unexpected_factory(_settings):
        raise AssertionError("unsupported vision must not construct network adapters")

    monkeypatch.setattr(module, "create_embedding", unexpected_factory)
    monkeypatch.setattr(module, "create_vision_captioner", unexpected_factory)
    settings = Settings(
        vision_enabled=True,
        vision_provider=provider,
        vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
        vision_model_id="vision-endpoint",
        vision_api_key="vision-secret",
    )

    exit_code = module.verify_volcengine_services(settings)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out.count("SKIP:") == 1
    assert "FAIL: Vision" in captured.out
    assert "reason=unsupported_provider" in captured.out
    assert "vision-secret" not in captured.out
    assert captured.err == ""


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


@pytest.mark.parametrize(
    ("service", "settings", "secret"),
    [
        (
            "Embedding",
            Settings(
                embedding_provider="volcengine",
                embedding_model="embed-endpoint",
                embedding_base_url="",
                embedding_api_key="partial-embed-secret",
            ),
            "partial-embed-secret",
        ),
        (
            "Embedding",
            Settings(
                embedding_provider="openai_compatible",
                embedding_model="",
                embedding_base_url="https://ark.cn-beijing.volces.com/api/v3",
                embedding_api_key="partial-embed-secret",
            ),
            "partial-embed-secret",
        ),
        (
            "Vision",
            Settings(
                vision_enabled=True,
                vision_provider="volcengine",
                vision_base_url="",
                vision_model_id="vision-endpoint",
                vision_api_key="partial-vision-secret",
            ),
            "partial-vision-secret",
        ),
        (
            "Vision",
            Settings(
                vision_enabled=True,
                vision_provider="openai-compatible",
                vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
                vision_model_id="",
                vision_api_key="partial-vision-secret",
            ),
            "partial-vision-secret",
        ),
    ],
)
def test_verifier_fails_partial_target_configuration_without_constructing_adapter(
    service,
    settings,
    secret,
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module()

    def unexpected_factory(_settings):
        raise AssertionError("partial configuration must not construct network adapters")

    monkeypatch.setattr(module, "create_embedding", unexpected_factory)
    monkeypatch.setattr(module, "create_vision_captioner", unexpected_factory)

    exit_code = module.verify_volcengine_services(settings)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert f"FAIL: {service}" in captured.out
    assert "reason=incomplete_configuration" in captured.out
    assert secret not in captured.out
    assert captured.err == ""


def test_verifier_redacts_malformed_embedding_url_without_raising(
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module()

    def unexpected_factory(_settings):
        raise AssertionError("malformed configuration must not construct network adapters")

    monkeypatch.setattr(module, "create_embedding", unexpected_factory)
    monkeypatch.setattr(module, "create_vision_captioner", unexpected_factory)
    settings = Settings(
        embedding_provider="volcengine",
        embedding_model="embed-endpoint",
        embedding_base_url="https://[",
        embedding_api_key="malformed-secret",
    )

    exit_code = module.verify_volcengine_services(settings)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert re.search(
        r"FAIL: Configuration reason=invalid_configuration elapsed_ms=\d+\.\d{3}",
        captured.out,
    )
    for forbidden in ("https://[", "malformed-secret", "ValueError", "Traceback"):
        assert forbidden not in captured.out
        assert forbidden not in captured.err
    assert captured.err == ""


def test_cli_redacts_unexpected_verifier_failure(monkeypatch, capsys) -> None:
    module = _load_script_module()
    monkeypatch.setattr(module, "load_external_env_file", lambda _path: None)
    monkeypatch.setattr(module.Settings, "load", lambda _path: Settings())

    def fail_safely(_settings):
        raise RuntimeError("CLI_SECRET_PROVIDER_BODY")

    monkeypatch.setattr(module, "verify_volcengine_services", fail_safely)

    exit_code = module.main(["--settings", "explicit.yaml", "--env-file", "explicit.env"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert re.search(
        r"FAIL: Configuration reason=invalid_configuration elapsed_ms=\d+\.\d{3}",
        captured.out,
    )
    assert "CLI_SECRET_PROVIDER_BODY" not in captured.out
    assert captured.err == ""


def test_verifier_loads_adjacent_diagnostic_despite_ambient_scripts_package(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    ambient_package = tmp_path / "scripts"
    ambient_package.mkdir()
    (ambient_package / "__init__.py").write_text("", encoding="utf-8")
    (ambient_package / "check_external_config.py").write_text(
        'raise RuntimeError("AMBIENT_DIAGNOSTIC_IMPORT_EXECUTED")\n',
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "scripts.check_external_config", raising=False)
    monkeypatch.delitem(sys.modules, "scripts", raising=False)

    module = _load_script_module()
    exit_code = module.verify_volcengine_services(Settings())

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out.count("SKIP:") == 2
    assert "AMBIENT_DIAGNOSTIC_IMPORT_EXECUTED" not in captured.out
    assert captured.err == ""


def test_powershell_wrapper_default_test_process_ignores_complete_ambient_volcengine_config(
    tmp_path,
) -> None:
    network_requests: list[str] = []

    class NetworkGuardHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib handler contract
            network_requests.append(self.path)
            self.send_response(503)
            self.end_headers()

        def log_message(self, _format, *_args) -> None:
            return None

    guard = ThreadingHTTPServer(("127.0.0.1", 0), NetworkGuardHandler)
    guard_thread = Thread(target=guard.serve_forever, daemon=True)
    guard_thread.start()

    ambient = tmp_path / "ambient"
    ambient.mkdir()
    (ambient / "sitecustomize.py").write_text(
        'print("AMBIENT_PYTHONPATH_EXECUTED")\n',
        encoding="utf-8",
    )
    env_file = tmp_path / "offline.env"
    env_file.write_text("# intentionally empty\n", encoding="utf-8")
    environment = os.environ.copy()
    guard_url = f"http://127.0.0.1:{guard.server_port}/v1"
    environment.update(
        {
            "AGENT_MINI_EMBEDDING_PROVIDER": "volcengine",
            "EMBED_API_KEY": "ambient-embedding-secret",
            "EMBED_BASE_URL": guard_url,
            "EMBED_MODEL_NAME": "ambient-embedding-model",
            "AGENT_MINI_ENABLE_VISION": "true",
            "AGENT_MINI_VISION_PROVIDER": "volcengine",
            "VISION_API_KEY": "ambient-vision-secret",
            "VISION_BASE_URL": guard_url,
            "VISION_MODEL_ID": "ambient-vision-model",
            "PYTHONPATH": str(ambient),
        }
    )
    for key in ALLOWED_EXTERNAL_ENV_KEYS:
        environment.pop(key, None)
    environment["AGENT_MINI_EMBEDDING_PROVIDER"] = "hash"
    environment["AGENT_MINI_ENABLE_VISION"] = "false"

    try:
        result = subprocess.run(
            [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ROOT / "scripts" / "verify_volcengine_services.ps1"),
                "-Settings",
                str(ROOT / "config" / "settings.yaml"),
                "-EnvFile",
                str(env_file),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
    finally:
        guard.shutdown()
        guard.server_close()
        guard_thread.join(timeout=5)

    assert result.returncode == 0
    assert result.stdout.count("SKIP:") == 2
    assert network_requests == []
    assert "AMBIENT_PYTHONPATH_EXECUTED" not in result.stdout
    assert "AMBIENT_PYTHONPATH_EXECUTED" not in result.stderr
