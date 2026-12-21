# 功能：提供 Web API 可选包的延迟入口与公网只读演示模式开关解析。
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

DEMO_READONLY_ENV = "AGENT_MINI_DEMO_READONLY"
WEB_CORS_ORIGINS_ENV = "AGENT_MINI_WEB_CORS_ORIGINS"
DEMO_READONLY_PAYLOAD: dict[str, str] = {
    "status": "forbidden",
    "code": "demo_readonly_mode",
    "message": "当前为公网只读演示环境，写操作已锁定",
}


def is_demo_readonly(override: bool | None = None) -> bool:
    """Resolve whether write operations are locked for public read-only demos."""
    if override is not None:
        return bool(override)
    raw = os.getenv(DEMO_READONLY_ENV, "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def create_app(
    settings: Any = None,
    *,
    service: Any = None,
    demo_readonly: bool | None = None,
    frontend_dist: str | Path | None = None,
    cors_origins: list[str] | None = None,
) -> Any:
    """Lazily construct the FastAPI app so core imports stay dependency-free."""
    try:
        from agent_mini.web_api.app import create_app as _create_app
    except ImportError as exc:
        raise ImportError(
            'Web API requires optional dependencies. Install with: pip install -e ".[web]"'
        ) from exc
    return _create_app(
        settings=settings,
        service=service,
        demo_readonly=demo_readonly,
        frontend_dist=frontend_dist,
        cors_origins=cors_origins,
    )


__all__ = [
    "DEMO_READONLY_ENV",
    "DEMO_READONLY_PAYLOAD",
    "WEB_CORS_ORIGINS_ENV",
    "create_app",
    "is_demo_readonly",
]
