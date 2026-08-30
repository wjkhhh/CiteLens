# 功能：验证外部 Provider CLI 在配置和运行失败时仅输出固定安全原因码。
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_mini.external_config import ALLOWED_EXTERNAL_ENV_KEYS

ROOT = Path(__file__).resolve().parents[1]
MALFORMED_URL = "https://provider.example:SENTINEL_PORT_SECRET/v1?token=SENTINEL_QUERY_SECRET"
CLI_CASES = (
    ("scripts/check_external_config.py", ()),
    (
        "scripts/verify_real_services.py",
        ("--skip-embedding", "--skip-qdrant", "--skip-llm"),
    ),
    ("scripts/verify_real_ingest_query.py", ()),
    ("scripts/verify_real_pdf_ingest_query.py", ()),
)


def _load_script_module(relative_path: str):
    script_path = ROOT / relative_path
    module_name = f"_external_cli_security_{script_path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _offline_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in ALLOWED_EXTERNAL_ENV_KEYS:
        environment.pop(key, None)
    environment["PYTHONPATH"] = str(ROOT / "src")
    return environment


@pytest.mark.parametrize(("relative_path", "extra_args"), CLI_CASES)
def test_cli_malformed_configuration_redacts_sentinel_from_combined_output(
    tmp_path,
    relative_path,
    extra_args,
) -> None:
    settings_path = tmp_path / "malformed-settings.yaml"
    settings_path.write_text(
        "providers:\n"
        "  embedding: hash\n"
        "  vector_store: local_chroma\n"
        "  sparse_store: bm25\n"
        "  vision: none\n"
        "vision:\n"
        "  enabled: false\n"
        f'  base_url: "{MALFORMED_URL}"\n',
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / relative_path),
            "--settings",
            str(settings_path),
            *extra_args,
        ],
        cwd=ROOT,
        env=_offline_environment(),
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )

    combined = result.stdout + result.stderr
    assert result.returncode == 1
    assert result.stdout.strip() == "FAIL: Configuration reason=invalid_configuration"
    assert result.stderr == ""
    for forbidden in (
        "SENTINEL_PORT_SECRET",
        "SENTINEL_QUERY_SECRET",
        "token=",
        "Traceback",
        "ValueError",
        MALFORMED_URL,
    ):
        assert forbidden not in combined


def test_real_pdf_cli_validates_configuration_before_optional_dependency_check(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module("scripts/verify_real_pdf_ingest_query.py")
    settings_path = tmp_path / "malformed-settings.yaml"
    settings_path.write_text(
        "providers:\n"
        "  embedding: hash\n"
        "  vector_store: local_chroma\n"
        "  sparse_store: bm25\n"
        "  vision: none\n"
        "vision:\n"
        "  enabled: false\n"
        f'  base_url: "{MALFORMED_URL}"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _name: None)

    exit_code = module.main(["--settings", str(settings_path)])

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert exit_code == 1
    assert captured.out.strip() == "FAIL: Configuration reason=invalid_configuration"
    assert captured.err == ""
    for forbidden in (
        "SENTINEL_PORT_SECRET",
        "SENTINEL_QUERY_SECRET",
        "token=",
        "Traceback",
        "ValueError",
        MALFORMED_URL,
    ):
        assert forbidden not in combined


def test_real_pdf_cli_validates_env_before_optional_dependency_check(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    module = _load_script_module("scripts/verify_real_pdf_ingest_query.py")
    env_path = tmp_path / "malformed.env"
    env_path.write_text(
        f"VISION_BASE_URL={MALFORMED_URL}\n",
        encoding="utf-8",
    )
    original_base_url = os.environ.get("VISION_BASE_URL")
    with monkeypatch.context() as isolated_environment:
        isolated_environment.setenv("VISION_BASE_URL", "")
        isolated_environment.setattr(
            module.importlib.util,
            "find_spec",
            lambda _name: None,
        )

        exit_code = module.main(["--env-file", str(env_path)])

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert exit_code == 1
    assert os.environ.get("VISION_BASE_URL") == original_base_url
    assert captured.out.strip() == "FAIL: Configuration reason=invalid_configuration"
    assert captured.err == ""
    for forbidden in (
        "SENTINEL_PORT_SECRET",
        "SENTINEL_QUERY_SECRET",
        "token=",
        "Traceback",
        "ValueError",
        MALFORMED_URL,
    ):
        assert forbidden not in combined


@pytest.mark.parametrize(
    ("relative_path", "service"),
    [
        ("scripts/verify_real_services.py", "Embedding"),
        ("scripts/verify_real_ingest_query.py", "Real ingest/query"),
        ("scripts/verify_real_pdf_ingest_query.py", "Real PDF ingest/query"),
    ],
)
def test_real_service_failure_output_redacts_arbitrary_provider_exception(
    relative_path,
    service,
    capsys,
) -> None:
    module = _load_script_module(relative_path)
    error = RuntimeError("SENTINEL_PROVIDER_BODY Authorization: Bearer SENTINEL_API_SECRET")

    module._fail(service, error)

    captured = capsys.readouterr()
    assert captured.out.strip() == f"FAIL: {service} - reason=provider_error"
    assert captured.err == ""
    for forbidden in (
        "SENTINEL_PROVIDER_BODY",
        "SENTINEL_API_SECRET",
        "Authorization",
        "RuntimeError",
    ):
        assert forbidden not in captured.out + captured.err
