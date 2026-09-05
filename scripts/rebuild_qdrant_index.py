# 功能：从只读 Qdrant 源 collection 安全克隆向量并重建本地 BM25 与 manifest。
from __future__ import annotations

import argparse
from dataclasses import asdict
from typing import Any

from agent_mini.config import Settings
from agent_mini.evaluation.qdrant_index_migration import (
    QdrantMigrationSummary,
    migrate_qdrant_index,
)
from agent_mini.libs.http import JsonHttpClient, JsonHttpError
from agent_mini.providers import create_bm25, create_manifest_store, create_vector_store
from agent_mini.runtime_config import json_for_stdout, load_runtime_settings


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("value must be positive")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Clone an existing Qdrant collection and rebuild local sparse indexes."
    )
    parser.add_argument("--source-collection", required=True)
    parser.add_argument("--settings", default=None)
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--batch-size", type=_positive_int, default=64)
    return parser


def ensure_target_collection_absent(
    settings: Settings,
    *,
    http: Any | None = None,
) -> None:
    """Fail closed unless Qdrant confirms that the configured target is absent."""
    if settings.vector_store_provider.lower() != "qdrant":
        raise ValueError("Target vector store provider must be qdrant.")
    client = http or JsonHttpClient()
    try:
        client.request_json(
            "GET",
            _collection_url(settings),
            headers=_headers(settings),
            timeout=settings.qdrant_timeout,
        )
    except JsonHttpError as exc:
        if exc.status_code == 404:
            return
        raise
    raise ValueError("Configured target Qdrant collection already exists.")


def create_target_collection_exclusively(
    settings: Settings,
    *,
    http: Any | None = None,
) -> None:
    """Create the target directly so a racing creator causes an HTTP conflict."""
    client = http or JsonHttpClient()
    client.request_json(
        "PUT",
        _collection_url(settings),
        headers=_headers(settings),
        payload={
            "vectors": {
                "size": settings.qdrant_vector_size,
                "distance": settings.qdrant_distance.capitalize(),
            }
        },
        timeout=settings.qdrant_timeout,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = None
    created_target = False
    try:
        settings = load_runtime_settings(args.settings, env_file=args.env_file)
        if settings.vector_store_provider.lower() != "qdrant":
            raise ValueError("Target vector store provider must be qdrant.")
        if args.source_collection == settings.qdrant_collection:
            raise ValueError("Source and target Qdrant collections must differ.")
        bm25 = create_bm25(settings)
        manifest_store = create_manifest_store(settings)
        if bm25.count() or manifest_store.list_all():
            raise ValueError("Local BM25 and manifest staging stores must be empty.")
        ensure_target_collection_absent(settings)
        create_target_collection_exclusively(settings)
        created_target = True
        target_store = create_vector_store(settings)
        target_store._collection_ready = True
        summary: QdrantMigrationSummary = migrate_qdrant_index(
            source_url=settings.qdrant_url,
            source_collection=args.source_collection,
            target_store=target_store,
            bm25=bm25,
            manifest_store=manifest_store,
            logical_collection=settings.default_collection,
            batch_size=args.batch_size,
            timeout=settings.qdrant_timeout,
        )
    except Exception as exc:
        if created_target and settings is not None:
            _delete_owned_target(settings)
        print(
            json_for_stdout(
                {
                    "status": "fail",
                    "reason": "qdrant_index_rebuild_failed",
                    "error": exc.__class__.__name__,
                }
            )
        )
        return 1
    print(json_for_stdout({"status": "ok", **asdict(summary)}))
    return 0


def _delete_owned_target(settings: Settings, *, http: Any | None = None) -> None:
    try:
        (http or JsonHttpClient()).request_json(
            "DELETE",
            _collection_url(settings),
            headers=_headers(settings),
            timeout=settings.qdrant_timeout,
        )
    except Exception:
        pass


def _collection_url(settings: Settings) -> str:
    return f"{settings.qdrant_url.rstrip('/')}/collections/{settings.qdrant_collection}"


def _headers(settings: Settings) -> dict[str, str]:
    return {"api-key": settings.qdrant_api_key} if settings.qdrant_api_key else {}


if __name__ == "__main__":
    raise SystemExit(main())
