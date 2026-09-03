# 功能：验证六页 Dashboard 分发、Streamlit 可选依赖和 launcher 命令构造。
from __future__ import annotations

import importlib
import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

PAGE_MODULES = (
    "overview",
    "documents",
    "ingestion",
    "query_trace",
    "ingestion_trace",
    "evaluation",
)
SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "start_dashboard.py"


def _load_launcher():
    spec = importlib.util.spec_from_file_location("start_dashboard", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dashboard_pages_expose_render_and_dispatch_in_approved_order() -> None:
    for name in PAGE_MODULES:
        module = importlib.import_module(f"agent_mini.dashboard.pages.{name}")
        assert callable(module.render)

    app = importlib.import_module("agent_mini.dashboard.app")
    assert list(app.PAGE_RENDERERS) == [
        "系统总览",
        "数据浏览器",
        "Ingestion 管理",
        "Query 追踪",
        "Ingestion 追踪",
        "评估面板",
    ]


def test_dashboard_services_import_does_not_import_streamlit(monkeypatch) -> None:
    monkeypatch.delitem(sys.modules, "streamlit", raising=False)

    importlib.reload(importlib.import_module("agent_mini.dashboard.services"))

    assert "streamlit" not in sys.modules


def test_dashboard_extra_is_optional_and_version_bounded() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    assert pyproject["project"]["optional-dependencies"]["dashboard"] == ["streamlit>=1.40,<2"]


def test_dashboard_launcher_help_does_not_require_streamlit() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "--settings" in result.stdout
    assert "--env-file" in result.stdout
    assert "--host" in result.stdout
    assert "--port" in result.stdout


def test_dashboard_launcher_builds_streamlit_command_and_forwards_settings(tmp_path) -> None:
    module = _load_launcher()
    calls = []

    def fake_runner(command, *, env):
        calls.append((command, env))
        return SimpleNamespace(returncode=0)

    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: test\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=dashboard-secret\n", encoding="utf-8")

    exit_code = module.main(
        [
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
            "--host",
            "127.0.0.1",
            "--port",
            "8765",
        ],
        runner=fake_runner,
        dependency_probe=lambda: True,
    )

    assert exit_code == 0
    command, environment = calls[0]
    assert command[:4] == [sys.executable, "-m", "streamlit", "run"]
    assert Path(command[4]).is_absolute()
    assert command[5:] == [
        "--server.address",
        "127.0.0.1",
        "--server.port",
        "8765",
    ]
    assert environment["AGENT_MINI_SETTINGS"] == str(settings_path.resolve())
    assert environment["AGENT_MINI_RUNTIME_ENV_FILE"] == str(env_path.resolve())
    assert environment["EMBED_API_KEY"] == "dashboard-secret"
    assert environment["DEEPEVAL_DISABLE_DOTENV"] == "1"
    assert environment["PYTHON_DOTENV_DISABLED"] == "1"
