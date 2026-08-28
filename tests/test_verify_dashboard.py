# 功能：验证 Dashboard 冒烟脚本在缺依赖时 SKIP、可用时离线初始化服务。
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from agent_mini.config import Settings

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "verify_dashboard.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("verify_dashboard", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verify_dashboard_skips_when_streamlit_is_unavailable() -> None:
    environment = os.environ.copy()
    environment["AGENT_MINI_DASHBOARD_FORCE_MISSING"] = "1"

    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        capture_output=True,
        check=False,
        text=True,
        env=environment,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "SKIP: Dashboard requires the dashboard extra"


def test_verify_dashboard_initializes_app_and_service_without_starting_server(
    tmp_path, capsys
) -> None:
    module = _load_script()
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")

    exit_code = module.main([], dependency_probe=lambda: True, settings_loader=lambda _: settings)

    assert exit_code == 0
    assert capsys.readouterr().out.strip() == ("PASS: Dashboard import and service initialization")
