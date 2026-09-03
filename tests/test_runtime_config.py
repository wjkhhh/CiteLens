# 功能：验证正式运行入口仅通过项目白名单安全加载默认或显式 .env。
from __future__ import annotations

import importlib
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_mini.external_config import ALLOWED_EXTERNAL_ENV_KEYS


def _clear_external_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ALLOWED_EXTERNAL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_runtime_settings_load_default_env_before_parsing_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺少统一加载器或加载顺序错误时，本测试必须失败。"""
    _clear_external_environment(monkeypatch)
    monkeypatch.delenv("UNRELATED_SECRET", raising=False)
    monkeypatch.setenv("DEEPEVAL_DISABLE_DOTENV", "0")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    monkeypatch.chdir(tmp_path)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "providers:\n"
        "  embedding: openai_compatible\n"
        "  embedding_dimension: 1024\n"
        "embedding:\n"
        "  base_url: https://example.invalid/v1\n"
        "  model: test-embedding\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "EMBED_API_KEY=allowed-embedding-secret\nUNRELATED_SECRET=must-not-load\n",
        encoding="utf-8",
    )

    module = importlib.import_module("agent_mini.runtime_config")
    settings = module.load_runtime_settings(settings_path)

    assert settings.embedding_api_key == "allowed-embedding-secret"
    assert "UNRELATED_SECRET" not in os.environ
    assert os.environ["DEEPEVAL_DISABLE_DOTENV"] == "1"
    assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"


def test_runtime_settings_explicit_env_file_overrides_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式 env 路径被忽略而误用根目录 .env 时，本测试必须失败。"""
    _clear_external_environment(monkeypatch)
    monkeypatch.chdir(tmp_path)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: runtime-test\n", encoding="utf-8")
    (tmp_path / ".env").write_text("EMBED_API_KEY=default-secret\n", encoding="utf-8")
    explicit_env = tmp_path / "selected.env"
    explicit_env.write_text("EMBED_API_KEY=explicit-secret\n", encoding="utf-8")

    module = importlib.import_module("agent_mini.runtime_config")
    settings = module.load_runtime_settings(settings_path, env_file=explicit_env)

    assert settings.embedding_api_key == "explicit-secret"


def test_runtime_settings_rejects_missing_explicit_env_file(
    tmp_path: Path,
) -> None:
    """显式路径拼错却被静默忽略时，本测试必须失败。"""
    module = importlib.import_module("agent_mini.runtime_config")

    with pytest.raises(FileNotFoundError):
        module.load_runtime_settings(env_file=tmp_path / "missing.env")


def test_runtime_settings_allows_missing_default_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """离线默认运行被强制要求提供 .env 时，本测试必须失败。"""
    _clear_external_environment(monkeypatch)
    monkeypatch.chdir(tmp_path)

    module = importlib.import_module("agent_mini.runtime_config")
    settings = module.load_runtime_settings(path=tmp_path / "missing-settings.yaml")

    assert settings.embedding_provider == "hash"
    assert settings.embedding_api_key == ""


def test_json_output_falls_back_to_ascii_when_stdout_encoding_cannot_represent_text() -> None:
    """Windows GBK 管道无法表示结果字符时，CLI 仍应输出有效 JSON。"""
    module = importlib.import_module("agent_mini.runtime_config")
    stream = io.TextIOWrapper(io.BytesIO(), encoding="gbk")

    rendered = module.json_for_stdout({"text": "条目 • 已完成"}, stream=stream)

    assert '"text": "\\u6761\\u76ee \\u2022 \\u5df2\\u5b8c\\u6210"' in rendered


def test_formal_entrypoint_hardens_dotenv_before_provider_import(tmp_path: Path) -> None:
    """Provider 导入发生在加固前时，第三方 dotenv 会越权加载非白名单变量。"""
    project_root = Path(__file__).resolve().parents[1]
    (tmp_path / ".env").write_text(
        "UNRELATED_SECRET=must-not-load-by-provider-import\n",
        encoding="utf-8",
    )
    environment = os.environ.copy()
    environment.pop("UNRELATED_SECRET", None)
    environment.pop("DEEPEVAL_DISABLE_DOTENV", None)
    environment.pop("PYTHON_DOTENV_DISABLED", None)
    python_path = [str(project_root / "src"), str(project_root)]
    if environment.get("PYTHONPATH"):
        python_path.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_path)
    script_path = project_root / "scripts" / "ingest.py"
    probe = (
        "import importlib.util, os; "
        f"spec = importlib.util.spec_from_file_location('probe_ingest', {str(script_path)!r}); "
        "module = importlib.util.module_from_spec(spec); "
        "spec.loader.exec_module(module); "
        "print('|'.join((os.getenv('UNRELATED_SECRET', 'absent'), "
        "os.getenv('DEEPEVAL_DISABLE_DOTENV', ''), "
        "os.getenv('PYTHON_DOTENV_DISABLED', ''))))"
    )

    completed = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "absent|1|1"
