# 功能：解析 FastAPI Web 工作台启动参数，探测可选依赖并启动 uvicorn 服务。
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
from agent_mini.web_api import DEMO_READONLY_ENV

harden_third_party_dotenv()

Runner = Callable[..., Any]
DependencyProbe = Callable[[], bool]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the agent-mini FastAPI Web Workbench API.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional allowlisted env file; defaults to .env when present.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host address.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port number.")
    parser.add_argument(
        "--demo-readonly",
        action="store_true",
        help="Enable public read-only demo mode (locks write endpoints with 403).",
    )
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload.")
    return parser


def _has_web_dependencies() -> bool:
    return (
        importlib.util.find_spec("fastapi") is not None
        and importlib.util.find_spec("uvicorn") is not None
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
    dependency_probe: DependencyProbe | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    load_runtime_settings(args.settings, env_file=args.env_file)
    probe = dependency_probe or _has_web_dependencies
    if not probe():
        print('Web API requires FastAPI and Uvicorn. Install with: pip install -e ".[web]"')
        return 2
    if args.port < 1 or args.port > 65535:
        print("Web API port must be between 1 and 65535.")
        return 2

    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "agent_mini.web_api.app:create_default_app",
        "--factory",
        "--host",
        args.host,
        "--port",
        str(args.port),
    ]
    if args.reload:
        command.append("--reload")

    environment = os.environ.copy()
    if args.settings:
        environment["AGENT_MINI_SETTINGS"] = str(Path(args.settings).resolve())
    if args.env_file:
        environment[RUNTIME_ENV_FILE_ENV] = str(Path(args.env_file).resolve())
    if args.demo_readonly:
        environment[DEMO_READONLY_ENV] = "true"

    completed = (runner or subprocess.run)(command, env=environment)
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
