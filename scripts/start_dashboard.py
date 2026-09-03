# 功能：解析 Dashboard 启动参数，并在依赖可用时调用 Streamlit 本地服务。
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from agent_mini.runtime_config import (
    RUNTIME_ENV_FILE_ENV,
    harden_third_party_dotenv,
    load_runtime_settings,
)

harden_third_party_dotenv()

Runner = Callable[..., Any]
DependencyProbe = Callable[[], bool]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the local agent-mini Dashboard.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Streamlit bind address.")
    parser.add_argument("--port", type=int, default=8501, help="Streamlit server port.")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
    dependency_probe: DependencyProbe | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    load_runtime_settings(args.settings, env_file=args.env_file)
    probe = dependency_probe or (lambda: importlib.util.find_spec("streamlit") is not None)
    if not probe():
        print('Dashboard requires Streamlit. Install with: pip install -e ".[dashboard]"')
        return 2
    if args.port < 1 or args.port > 65535:
        print("Dashboard port must be between 1 and 65535.")
        return 2

    app_path = (
        Path(__file__).resolve().parents[1] / "src" / "agent_mini" / "dashboard" / "app.py"
    ).resolve()
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app_path),
        "--server.address",
        args.host,
        "--server.port",
        str(args.port),
    ]
    environment = os.environ.copy()
    if args.settings:
        environment["AGENT_MINI_SETTINGS"] = str(Path(args.settings).resolve())
    if args.env_file:
        environment[RUNTIME_ENV_FILE_ENV] = str(Path(args.env_file).resolve())
    completed = (runner or subprocess.run)(command, env=environment)
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
