# 功能：加载项目配置文件与环境变量，生成运行时 Settings。
"""Configuration loading for agent-mini."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_mini.external_config import reject_plaintext_secrets, validate_external_url

DEFAULT_SETTINGS_PATH = Path("config/settings.yaml")


@dataclass(frozen=True)
class Settings:
    project_name: str = "agent-mini"
    settings_path: Path | None = None
    data_dir: Path = Path("data")
    log_dir: Path = Path("logs")
    default_collection: str = "default"
    pdf_parser: str = "markitdown"
    ingestion_chunk_size: int = 1000
    ingestion_chunk_overlap: int = 100
    retrieval_top_k: int = 5
    retrieval_candidate_multiplier: int = 3
    retrieval_rrf_rank_constant: int = 60
    retrieval_dense_weight: float = 0.7
    retrieval_sparse_weight: float = 0.3
    retrieval_query_expansion_profile: str = "none"
    retrieval_query_expansion_collections: tuple[str, ...] = ()
    retrieval_candidate_selection_profile: str = "none"
    retrieval_candidate_selection_collections: tuple[str, ...] = ()
    reranker_provider: str = "none"
    reranker_top_m: int = 8
    reranker_fusion_rank_weight: float = 0.0
    reranker_timeout_seconds: int = 20
    reranker_failure_threshold: int = 2
    reranker_cooldown_seconds: int = 60
    reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    reranker_max_length: int = 512
    no_answer_min_score: float = 0.2
    no_answer_min_rerank_score: float | None = None
    no_answer_min_sources: int = 1
    citation_required: bool = True
    embedding_provider: str = "hash"
    embedding_dimension: int = 128
    embedding_model: str = "hash-embedding-v1"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_batch_size: int = 10
    embedding_timeout: int = 30
    embedding_max_retries: int = 2
    embedding_retry_backoff_seconds: float = 1.0
    vector_store_provider: str = "local_chroma"
    sparse_store_provider: str = "bm25"
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    qdrant_collection: str = "default"
    qdrant_vector_size: int = 128
    qdrant_distance: str = "cosine"
    qdrant_timeout: int = 30
    llm_provider: str = "none"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model_id: str = ""
    llm_timeout: int = 60
    llm_answer_enabled: bool = False
    vision_enabled: bool = False
    vision_provider: str = "none"
    vision_base_url: str = ""
    vision_model_id: str = ""
    vision_api_key: str = ""
    vision_timeout: int = 60
    vision_max_images_per_pdf: int = 20
    vision_min_width: int = 64
    vision_min_height: int = 64
    vision_max_image_bytes: int = 4194304
    image_captions_include_in_retrieval: bool = False
    image_caption_max_chars: int = 500

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> Settings:
        settings_path = _resolve_settings_path(path)
        raw = _load_settings_file(settings_path) if settings_path and settings_path.exists() else {}
        reject_plaintext_secrets(raw)

        data_dir = Path(_env("AGENT_MINI_DATA_DIR", _get(raw, "paths.data_dir", "data")))
        log_dir = Path(_env("AGENT_MINI_LOG_DIR", _get(raw, "paths.log_dir", "logs")))
        default_collection = str(_get(raw, "collections.default", "default"))

        embedding_provider = str(
            _env(
                "AGENT_MINI_EMBEDDING_PROVIDER",
                _env("EMBED_MODEL_TYPE", _get(raw, "providers.embedding", "hash")),
            )
        )
        qdrant_url = str(_env("QDRANT_URL", _get(raw, "qdrant.url", "")))
        vector_store_provider = str(
            _env(
                "AGENT_MINI_VECTOR_STORE_PROVIDER",
                _get(raw, "providers.vector_store", "qdrant" if qdrant_url else "local_chroma"),
            )
        )
        llm_base_url = str(_env("LLM_BASE_URL", _get(raw, "llm.base_url", "")))
        llm_api_key = str(_env("LLM_API_KEY", _get(raw, "llm.api_key", "")))
        default_llm_provider = "deepseek" if llm_base_url and llm_api_key else "none"
        llm_provider = str(
            _env(
                "AGENT_MINI_LLM_PROVIDER",
                _env("LLM_PROVIDER", _get(raw, "providers.llm", default_llm_provider)),
            )
        )
        vision_base_url = str(_env("VISION_BASE_URL", _get(raw, "vision.base_url", "")))
        raw_min_rerank_score = _get(raw, "no_answer.min_rerank_score", None)
        ingestion_chunk_size = int(
            _env("AGENT_MINI_CHUNK_SIZE", _get(raw, "ingestion.chunk_size", 1000))
        )
        ingestion_chunk_overlap = int(
            _env("AGENT_MINI_CHUNK_OVERLAP", _get(raw, "ingestion.chunk_overlap", 100))
        )
        if ingestion_chunk_size <= 0:
            raise ValueError("ingestion.chunk_size must be positive")
        if ingestion_chunk_overlap < 0 or ingestion_chunk_overlap >= ingestion_chunk_size:
            raise ValueError(
                "ingestion.chunk_overlap must be >= 0 and smaller than ingestion.chunk_size"
            )

        return cls(
            project_name=str(_get(raw, "project.name", "agent-mini")),
            settings_path=settings_path,
            data_dir=data_dir,
            log_dir=log_dir,
            default_collection=default_collection,
            pdf_parser=str(_env("AGENT_MINI_PDF_PARSER", _get(raw, "pdf.parser", "markitdown"))),
            ingestion_chunk_size=ingestion_chunk_size,
            ingestion_chunk_overlap=ingestion_chunk_overlap,
            retrieval_top_k=int(_get(raw, "retrieval.top_k", 5)),
            retrieval_candidate_multiplier=int(_get(raw, "retrieval.candidate_multiplier", 3)),
            retrieval_rrf_rank_constant=int(_get(raw, "retrieval.rrf_rank_constant", 60)),
            retrieval_dense_weight=float(_get(raw, "retrieval.dense_weight", 0.7)),
            retrieval_sparse_weight=float(_get(raw, "retrieval.sparse_weight", 0.3)),
            retrieval_query_expansion_profile=_query_expansion_profile(
                _get(raw, "retrieval.query_expansion_profile", "none")
            ),
            retrieval_query_expansion_collections=_string_tuple(
                _get(raw, "retrieval.query_expansion_collections", []),
                name="retrieval.query_expansion_collections",
            ),
            retrieval_candidate_selection_profile=_candidate_selection_profile(
                _get(raw, "retrieval.candidate_selection_profile", "none")
            ),
            retrieval_candidate_selection_collections=_string_tuple(
                _get(raw, "retrieval.candidate_selection_collections", []),
                name="retrieval.candidate_selection_collections",
            ),
            reranker_provider=str(
                _env("AGENT_MINI_RERANKER_PROVIDER", _get(raw, "providers.reranker", "none"))
            ),
            reranker_top_m=int(_env("AGENT_MINI_RERANKER_TOP_M", _get(raw, "reranker.top_m", 8))),
            reranker_fusion_rank_weight=_bounded_float(
                _env(
                    "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT",
                    _get(raw, "reranker.fusion_rank_weight", 0.0),
                ),
                name="reranker.fusion_rank_weight",
                minimum=0.0,
                maximum=1.0,
            ),
            reranker_timeout_seconds=int(
                _env(
                    "AGENT_MINI_RERANKER_TIMEOUT_SECONDS", _get(raw, "reranker.timeout_seconds", 20)
                )
            ),
            reranker_failure_threshold=int(
                _env(
                    "AGENT_MINI_RERANKER_FAILURE_THRESHOLD",
                    _get(raw, "reranker.failure_threshold", 2),
                )
            ),
            reranker_cooldown_seconds=int(
                _env(
                    "AGENT_MINI_RERANKER_COOLDOWN_SECONDS",
                    _get(raw, "reranker.cooldown_seconds", 60),
                )
            ),
            reranker_model=str(
                _env(
                    "AGENT_MINI_RERANKER_MODEL",
                    _get(raw, "reranker.model", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"),
                )
            ),
            reranker_max_length=int(
                _env("AGENT_MINI_RERANKER_MAX_LENGTH", _get(raw, "reranker.max_length", 512))
            ),
            no_answer_min_score=float(_get(raw, "no_answer.min_score", 0.2)),
            no_answer_min_rerank_score=(
                float(raw_min_rerank_score) if raw_min_rerank_score is not None else None
            ),
            no_answer_min_sources=int(_get(raw, "no_answer.min_sources", 1)),
            citation_required=bool(_get(raw, "no_answer.citation_required", True)),
            embedding_provider=embedding_provider,
            embedding_dimension=int(
                _env(
                    "EMBEDDING_DIMENSION",
                    _env("QDRANT_VECTOR_SIZE", _get(raw, "providers.embedding_dimension", 128)),
                )
            ),
            embedding_model=str(_env("EMBED_MODEL_NAME", _get(raw, "embedding.model", ""))),
            embedding_base_url=str(_env("EMBED_BASE_URL", _get(raw, "embedding.base_url", ""))),
            embedding_api_key=str(_env("EMBED_API_KEY", _get(raw, "embedding.api_key", ""))),
            embedding_batch_size=int(
                _env("EMBED_BATCH_SIZE", _get(raw, "embedding.batch_size", 10))
            ),
            embedding_timeout=int(_env("EMBED_TIMEOUT", _get(raw, "embedding.timeout", 30))),
            embedding_max_retries=_non_negative_int(
                _env("EMBED_MAX_RETRIES", _get(raw, "embedding.max_retries", 2)),
                name="embedding.max_retries",
            ),
            embedding_retry_backoff_seconds=_non_negative_float(
                _env(
                    "EMBED_RETRY_BACKOFF_SECONDS",
                    _get(raw, "embedding.retry_backoff_seconds", 1.0),
                ),
                name="embedding.retry_backoff_seconds",
            ),
            vector_store_provider=vector_store_provider,
            sparse_store_provider=str(
                _env(
                    "AGENT_MINI_SPARSE_STORE_PROVIDER",
                    _get(raw, "providers.sparse_store", "bm25"),
                )
            ),
            qdrant_url=qdrant_url,
            qdrant_api_key=str(_env("QDRANT_API_KEY", _get(raw, "qdrant.api_key", ""))),
            qdrant_collection=str(
                _env("QDRANT_COLLECTION", _get(raw, "qdrant.collection", default_collection))
            ),
            qdrant_vector_size=int(
                _env("QDRANT_VECTOR_SIZE", _get(raw, "qdrant.vector_size", 128))
            ),
            qdrant_distance=str(_env("QDRANT_DISTANCE", _get(raw, "qdrant.distance", "cosine"))),
            qdrant_timeout=int(_env("QDRANT_TIMEOUT", _get(raw, "qdrant.timeout", 30))),
            llm_provider=llm_provider,
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            llm_model_id=str(_env("LLM_MODEL_ID", _get(raw, "llm.model", ""))),
            llm_timeout=int(_env("LLM_TIMEOUT", _get(raw, "llm.timeout", 60))),
            llm_answer_enabled=_parse_bool(
                _env("AGENT_MINI_ENABLE_LLM_ANSWER", _get(raw, "llm.answer_enabled", False))
            ),
            vision_enabled=_parse_bool(
                _env("AGENT_MINI_ENABLE_VISION", _get(raw, "vision.enabled", False))
            ),
            vision_provider=str(
                _env("AGENT_MINI_VISION_PROVIDER", _get(raw, "providers.vision", "none"))
            ),
            vision_base_url=(
                validate_external_url(vision_base_url, field_name="vision.base_url")
                if vision_base_url
                else ""
            ),
            vision_model_id=str(_env("VISION_MODEL_ID", _get(raw, "vision.model", ""))),
            vision_api_key=str(_env("VISION_API_KEY", _get(raw, "vision.api_key", ""))),
            vision_timeout=_positive_int(
                _env("VISION_TIMEOUT", _get(raw, "vision.timeout", 60)),
                name="vision.timeout",
            ),
            vision_max_images_per_pdf=_positive_int(
                _env("VISION_MAX_IMAGES_PER_PDF", _get(raw, "vision.max_images_per_pdf", 20)),
                name="vision.max_images_per_pdf",
            ),
            vision_min_width=_positive_int(
                _env("VISION_MIN_WIDTH", _get(raw, "vision.min_width", 64)),
                name="vision.min_width",
            ),
            vision_min_height=_positive_int(
                _env("VISION_MIN_HEIGHT", _get(raw, "vision.min_height", 64)),
                name="vision.min_height",
            ),
            vision_max_image_bytes=_positive_int(
                _env("VISION_MAX_IMAGE_BYTES", _get(raw, "vision.max_image_bytes", 4194304)),
                name="vision.max_image_bytes",
            ),
            image_captions_include_in_retrieval=_parse_bool(
                _env(
                    "AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL",
                    _get(raw, "image_captions.include_in_retrieval", False),
                )
            ),
            image_caption_max_chars=_positive_int(
                _env(
                    "AGENT_MINI_IMAGE_CAPTION_MAX_CHARS",
                    _get(raw, "image_captions.max_chars_per_caption", 500),
                ),
                name="image_captions.max_chars_per_caption",
            ),
        )


def _env(name: str, default: Any) -> Any:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def _resolve_settings_path(path: str | os.PathLike[str] | None) -> Path | None:
    if path is not None:
        return Path(path)

    env_path = os.environ.get("AGENT_MINI_SETTINGS")
    if env_path:
        return Path(env_path)

    return DEFAULT_SETTINGS_PATH if DEFAULT_SETTINGS_PATH.exists() else None


def _load_settings_file(path: Path) -> dict[str, Any]:
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        return _parse_simple_yaml(path.read_text(encoding="utf-8"))

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Settings file must contain a mapping: {path}")
    return data


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, result)]

    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"Unsupported settings line {line_number}: {line}")

        indent = len(line) - len(line.lstrip(" "))
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        raw_value = raw_value.strip()

        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if raw_value == "":
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _parse_scalar(raw_value)

    return result


def _parse_scalar(value: str) -> Any:
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "none"}:
        return None

    quoted = (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    )
    if quoted:
        return value[1:-1]

    try:
        return int(value)
    except ValueError:
        pass

    try:
        return float(value)
    except ValueError:
        return value


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return bool(value)


def _positive_int(value: Any, *, name: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise ValueError(f"{name} must be positive.")
    return parsed


def _non_negative_int(value: Any, *, name: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise ValueError(f"{name} must be non-negative.")
    return parsed


def _non_negative_float(value: Any, *, name: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{name} must be a finite non-negative number.")
    return parsed


def _bounded_float(value: Any, *, name: str, minimum: float, maximum: float) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return parsed


def _get(data: dict[str, Any], dotted_key: str, default: Any) -> Any:
    current: Any = data
    for part in dotted_key.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _string_tuple(value: Any, *, name: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return tuple(item.strip() for item in value.split(",") if item.strip())
    if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list or comma-separated string.")
    return tuple(item.strip() for item in value if item.strip())


def _query_expansion_profile(value: Any) -> str:
    profile = str(value).strip().lower()
    if profile not in {"none", "finance"}:
        raise ValueError("retrieval.query_expansion_profile must be 'none' or 'finance'.")
    return profile


def _candidate_selection_profile(value: Any) -> str:
    profile = str(value).strip().lower()
    if profile not in {"none", "finance_period"}:
        raise ValueError(
            "retrieval.candidate_selection_profile must be 'none' or 'finance_period'."
        )
    return profile
