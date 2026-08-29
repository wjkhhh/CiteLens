# 功能：输出外部 Provider 配置的安全诊断信息，不泄露密钥或完整 URL。
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from agent_mini.config import Settings
from agent_mini.external_config import load_external_env_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Print safe external-provider configuration diagnostics."
    )
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument("--env-file", default=None, help="Optional .env file to load first.")
    return parser


def build_safe_diagnostic(settings: Settings) -> dict[str, object]:
    return {
        "embedding": {
            "provider": settings.embedding_provider,
            "url": _safe_url_parts(settings.embedding_base_url),
            "model": settings.embedding_model,
            "dimension": settings.embedding_dimension,
            "timeout": settings.embedding_timeout,
            "batch_size": settings.embedding_batch_size,
            "api_key_configured": bool(settings.embedding_api_key),
        },
        "vector_store": {
            "provider": settings.vector_store_provider,
            "url": _safe_url_parts(settings.qdrant_url),
            "collection": settings.qdrant_collection,
            "dimension": settings.qdrant_vector_size,
            "timeout": settings.qdrant_timeout,
            "api_key_configured": bool(settings.qdrant_api_key),
        },
        "llm": {
            "provider": settings.llm_provider,
            "url": _safe_url_parts(settings.llm_base_url),
            "model": settings.llm_model_id,
            "timeout": settings.llm_timeout,
            "api_key_configured": bool(settings.llm_api_key),
            "answer_enabled": settings.llm_answer_enabled,
        },
        "vision": {
            "enabled": settings.vision_enabled,
            "provider": settings.vision_provider,
            "url": _safe_url_parts(settings.vision_base_url),
            "model": settings.vision_model_id,
            "api_key_configured": bool(settings.vision_api_key),
            "limits": {
                "timeout": settings.vision_timeout,
                "max_images_per_pdf": settings.vision_max_images_per_pdf,
                "min_width": settings.vision_min_width,
                "min_height": settings.vision_min_height,
                "max_image_bytes": settings.vision_max_image_bytes,
            },
        },
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.env_file:
        load_external_env_file(Path(args.env_file))
    settings = Settings.load(args.settings)
    print(json.dumps(build_safe_diagnostic(settings), ensure_ascii=False, indent=2))
    return 0


def _safe_url_parts(value: str) -> dict[str, str] | None:
    if not value:
        return None
    parsed = urlsplit(value)
    return {"scheme": parsed.scheme, "host": parsed.hostname or ""}


if __name__ == "__main__":
    raise SystemExit(main())
