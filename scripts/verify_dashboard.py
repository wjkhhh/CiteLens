# 功能：离线探测 Dashboard 可选依赖，并验证 app 导入和服务初始化。
from __future__ import annotations

import argparse
import importlib.util
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_mini.config import Settings
from agent_mini.dashboard.app import PAGE_RENDERERS
from agent_mini.dashboard.services import DashboardService

DependencyProbe = Callable[[], bool]
SettingsLoader = Callable[[str | None], Settings]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify Dashboard imports without a server.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    dependency_probe: DependencyProbe | None = None,
    settings_loader: SettingsLoader | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    force_missing = os.environ.get("AGENT_MINI_DASHBOARD_FORCE_MISSING") == "1"
    probe = dependency_probe or (lambda: importlib.util.find_spec("streamlit") is not None)
    if force_missing or not probe():
        print("SKIP: Dashboard requires the dashboard extra")
        return 0

    if settings_loader is not None:
        settings = settings_loader(args.settings)
        DashboardService(settings)
    elif args.settings:
        DashboardService(Settings.load(args.settings))
    else:
        with TemporaryDirectory(prefix="agent-mini-dashboard-") as directory:
            root = Path(directory)
            DashboardService(Settings(data_dir=root / "data", log_dir=root / "logs"))
    if len(PAGE_RENDERERS) != 6:
        print("ERROR: Dashboard page registry is incomplete")
        return 1
    print("PASS: Dashboard import and service initialization")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
