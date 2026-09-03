# 功能：在正式运行入口中加固第三方 dotenv 行为并安全加载项目运行配置。
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import IO, Any

from agent_mini.config import Settings
from agent_mini.external_config import load_external_env_file

DEFAULT_RUNTIME_ENV_PATH = Path(".env")
RUNTIME_ENV_FILE_ENV = "AGENT_MINI_RUNTIME_ENV_FILE"


def harden_third_party_dotenv() -> None:
    """Prevent optional dependencies from loading arbitrary dotenv keys."""
    os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"


def json_for_stdout(
    payload: Any,
    *,
    indent: int | None = 2,
    sort_keys: bool = False,
    stream: IO[str] | None = None,
) -> str:
    """Serialize readable JSON, escaping Unicode when stdout cannot encode it."""
    output_stream = stream or sys.stdout
    rendered = json.dumps(
        payload,
        ensure_ascii=False,
        indent=indent,
        sort_keys=sort_keys,
    )
    encoding = getattr(output_stream, "encoding", None) or "utf-8"
    try:
        rendered.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return json.dumps(payload, ensure_ascii=True, indent=indent, sort_keys=sort_keys)
    return rendered


def load_runtime_settings(
    path: str | os.PathLike[str] | None = None,
    *,
    env_file: str | os.PathLike[str] | None = None,
) -> Settings:
    """Load an allowlisted env file before constructing runtime settings."""
    harden_third_party_dotenv()
    explicit_env_file = env_file is not None
    env_path = Path(env_file) if explicit_env_file else DEFAULT_RUNTIME_ENV_PATH
    if env_path.is_file():
        load_external_env_file(env_path)
    elif explicit_env_file:
        raise FileNotFoundError(f"Runtime env file was not found: {env_path}")
    return Settings.load(path)
