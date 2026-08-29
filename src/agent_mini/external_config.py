# 功能：安全加载外部 Provider 环境变量并拒绝 YAML 明文密钥。
"""Shared security primitives for external-provider configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALLOWED_EXTERNAL_ENV_KEYS: frozenset[str] = frozenset(
    {
        "AGENT_MINI_DATA_DIR",
        "AGENT_MINI_EMBEDDING_PROVIDER",
        "AGENT_MINI_ENABLE_LLM_ANSWER",
        "AGENT_MINI_ENABLE_VISION",
        "AGENT_MINI_IMAGE_CAPTION_MAX_CHARS",
        "AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL",
        "AGENT_MINI_LLM_PROVIDER",
        "AGENT_MINI_LOG_DIR",
        "AGENT_MINI_RERANKER_COOLDOWN_SECONDS",
        "AGENT_MINI_RERANKER_FAILURE_THRESHOLD",
        "AGENT_MINI_RERANKER_MAX_LENGTH",
        "AGENT_MINI_RERANKER_MODEL",
        "AGENT_MINI_RERANKER_PROVIDER",
        "AGENT_MINI_RERANKER_TIMEOUT_SECONDS",
        "AGENT_MINI_RERANKER_TOP_M",
        "AGENT_MINI_SETTINGS",
        "AGENT_MINI_SPARSE_STORE_PROVIDER",
        "AGENT_MINI_VECTOR_STORE_PROVIDER",
        "AGENT_MINI_VISION_PROVIDER",
        "EMBED_API_KEY",
        "EMBED_BASE_URL",
        "EMBED_BATCH_SIZE",
        "EMBED_MODEL_NAME",
        "EMBED_MODEL_TYPE",
        "EMBED_TIMEOUT",
        "EMBEDDING_DIMENSION",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL_ID",
        "LLM_PROVIDER",
        "LLM_TIMEOUT",
        "QDRANT_API_KEY",
        "QDRANT_COLLECTION",
        "QDRANT_DISTANCE",
        "QDRANT_TIMEOUT",
        "QDRANT_URL",
        "QDRANT_VECTOR_SIZE",
        "VISION_API_KEY",
        "VISION_BASE_URL",
        "VISION_MAX_IMAGE_BYTES",
        "VISION_MAX_IMAGES_PER_PDF",
        "VISION_MIN_HEIGHT",
        "VISION_MIN_WIDTH",
        "VISION_MODEL_ID",
        "VISION_TIMEOUT",
    }
)
SENSITIVE_YAML_PATHS = (
    "embedding.api_key",
    "vision.api_key",
    "llm.api_key",
    "qdrant.api_key",
)


@dataclass(frozen=True)
class ExternalEnvLoadReport:
    loaded_keys: tuple[str, ...]
    ignored_keys: tuple[str, ...]


def load_external_env_file(path: str | Path) -> ExternalEnvLoadReport:
    """Load only project-owned environment keys and return key names, never values."""
    env_path = Path(path)
    loaded_keys: list[str] = []
    ignored_keys: list[str] = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key not in ALLOWED_EXTERNAL_ENV_KEYS:
            ignored_keys.append(key)
            continue
        os.environ[key] = value.strip().strip('"').strip("'")
        loaded_keys.append(key)
    return ExternalEnvLoadReport(tuple(loaded_keys), tuple(ignored_keys))


def reject_plaintext_secrets(raw: dict[str, Any]) -> None:
    """Reject every configured sensitive YAML path, including an empty value."""
    for path in SENSITIVE_YAML_PATHS:
        if _contains_path(raw, path):
            raise ValueError(f"Plaintext secret is not allowed in settings: {path}")


def _contains_path(raw: dict[str, Any], dotted_path: str) -> bool:
    current: Any = raw
    for part in dotted_path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True
