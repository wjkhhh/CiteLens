# 功能：创建 FastAPI Web 工作台应用，装配 CORS、GZip 压缩、只读门控、API 路由与缓存化 SPA 托管。
from __future__ import annotations

import inspect
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware import gzip as starlette_gzip
from starlette.responses import Response

from agent_mini.config import Settings
from agent_mini.dashboard.services import DashboardService
from agent_mini.libs.reranker.cross_encoder import CrossEncoderReranker
from agent_mini.runtime_config import RUNTIME_ENV_FILE_ENV, load_runtime_settings
from agent_mini.web_api import WEB_CORS_ORIGINS_ENV, is_demo_readonly
from agent_mini.web_api.routes import build_api_router
from agent_mini.web_api.schemas import DemoReadOnlyError

IMMUTABLE_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
HTML_NO_CACHE_CONTROL = "no-cache"


class _ImmutableAssetsStaticFiles(StaticFiles):
    """Serve content-hashed Vite assets with long-lived immutable browser caching."""

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200 and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = IMMUTABLE_ASSET_CACHE_CONTROL
        return response


DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]


def _resolve_cors_origins(override: list[str] | None = None) -> list[str]:
    if override is not None:
        return list(override)
    raw = os.getenv(WEB_CORS_ORIGINS_ENV, "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _default_frontend_dist() -> Path:
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


def create_app(
    settings: Settings | None = None,
    *,
    service: DashboardService | None = None,
    demo_readonly: bool | None = None,
    frontend_dist: str | Path | None = None,
    cors_origins: list[str] | None = None,
    reranker_capability_probe: Callable[[Settings], dict[str, Any]] | None = None,
    cross_encoder_factory: Callable[[str, int], CrossEncoderReranker] | None = None,
) -> FastAPI:
    """Create the FastAPI application wrapping DashboardService and MCP tools."""
    resolved_settings = settings or (service.settings if service is not None else Settings.load())
    resolved_service = service or DashboardService(resolved_settings)
    readonly_enabled = is_demo_readonly(demo_readonly)

    app = FastAPI(
        title="CiteLens Web Workbench API",
        version="0.1.0",
        description="CiteLens observable retrieval & MCP workbench backend powered by FastAPI.",
    )
    app.state.settings = resolved_settings
    app.state.service = resolved_service
    app.state.demo_readonly = readonly_enabled

    origins = _resolve_cors_origins(cors_origins)
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    gzip_kwargs: dict[str, Any] = {"minimum_size": 1024, "compresslevel": 6}
    if "exclude_content_types" in inspect.signature(GZipMiddleware.__init__).parameters:
        default_excluded = getattr(starlette_gzip, "DEFAULT_EXCLUDED_CONTENT_TYPES", ())
        gzip_kwargs["exclude_content_types"] = tuple(default_excluded) + ("application/pdf",)
    app.add_middleware(GZipMiddleware, **gzip_kwargs)

    @app.exception_handler(DemoReadOnlyError)
    async def handle_demo_readonly(_request: Request, exc: DemoReadOnlyError) -> JSONResponse:
        return JSONResponse(status_code=403, content=exc.payload)

    app.include_router(
        build_api_router(
            resolved_service,
            demo_readonly=readonly_enabled,
            reranker_capability_probe=reranker_capability_probe,
            cross_encoder_factory=cross_encoder_factory,
        )
    )

    dist_dir = Path(frontend_dist).resolve() if frontend_dist else _default_frontend_dist()
    _mount_frontend_spa(app, dist_dir)
    return app


def _mount_frontend_spa(app: FastAPI, dist_dir: Path) -> None:
    index_html = dist_dir / "index.html"
    if not dist_dir.is_dir() or not index_html.is_file():
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount(
            "/assets",
            _ImmutableAssetsStaticFiles(directory=str(assets_dir)),
            name="frontend-assets",
        )

    @app.get("/", include_in_schema=False)
    async def serve_spa_root() -> FileResponse:
        return FileResponse(str(index_html), headers={"Cache-Control": HTML_NO_CACHE_CONTROL})

    @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
    async def serve_spa_fallback(full_path: str) -> FileResponse | JSONResponse:
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (dist_dir / full_path).resolve(strict=False)
        if candidate.is_relative_to(dist_dir) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(index_html), headers={"Cache-Control": HTML_NO_CACHE_CONTROL})


def create_default_app() -> FastAPI:
    """Factory entrypoint for uvicorn CLI invocation."""
    settings_path = os.getenv("AGENT_MINI_SETTINGS") or None
    env_file = os.getenv(RUNTIME_ENV_FILE_ENV) or None
    settings = load_runtime_settings(settings_path, env_file=env_file)
    return create_app(settings=settings)
