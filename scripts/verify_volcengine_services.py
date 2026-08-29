# 功能：显式验证火山 Embedding 与视觉服务，并仅输出安全的计数和耗时诊断。
from __future__ import annotations

import argparse
import importlib.util
import struct
import time
import zlib
from collections.abc import Mapping
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.external_config import load_external_env_file
from agent_mini.providers import create_embedding, create_vision_captioner

_VOLCENGINE_COMPATIBLE_PROVIDERS = frozenset(
    {"volcengine", "openai_compatible", "openai-compatible"}
)
_EMBEDDING_SMOKE_TEXT = "agent-mini volcengine embedding smoke"
build_safe_diagnostic = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Explicitly verify configured Volcengine embedding and vision services."
    )
    parser.add_argument("--settings", required=True, help="Explicit settings YAML path.")
    parser.add_argument("--env-file", required=True, help="Explicit allowlisted .env path.")
    return parser


def verify_volcengine_services(settings: Settings) -> int:
    """Call only fully configured external services and return a process-style exit code."""
    started = time.perf_counter()
    try:
        diagnostic = _diagnostic_builder()(settings)
        return _verify_configured_services(settings, diagnostic)
    except Exception:
        _print_configuration_failure(elapsed_ms=(time.perf_counter() - started) * 1000)
        return 1


def _verify_configured_services(
    settings: Settings,
    diagnostic: Mapping[str, object],
) -> int:
    failures = 0
    embedding_diagnostic = _section(diagnostic, "embedding")
    embedding_state = _embedding_configuration_state(settings)
    if embedding_state == "configured":
        if not _verify_embedding(settings, embedding_diagnostic):
            failures += 1
    elif embedding_state == "incomplete":
        _print_status(
            "FAIL",
            "Embedding",
            embedding_diagnostic,
            elapsed_ms=0.0,
            reason="incomplete_configuration",
        )
        failures += 1
    else:
        _print_status("SKIP", "Embedding", embedding_diagnostic, elapsed_ms=0.0)

    vision_diagnostic = _section(diagnostic, "vision")
    vision_state = _vision_configuration_state(settings)
    if vision_state == "configured":
        if not _verify_vision(settings, vision_diagnostic):
            failures += 1
    elif vision_state == "unsupported":
        _print_status(
            "FAIL",
            "Vision",
            vision_diagnostic,
            elapsed_ms=0.0,
            reason="unsupported_provider",
        )
        failures += 1
    elif vision_state == "incomplete":
        _print_status(
            "FAIL",
            "Vision",
            vision_diagnostic,
            elapsed_ms=0.0,
            reason="incomplete_configuration",
        )
        failures += 1
    else:
        _print_status("SKIP", "Vision", vision_diagnostic, elapsed_ms=0.0)

    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started = time.perf_counter()
    try:
        load_external_env_file(Path(args.env_file))
        settings = Settings.load(args.settings)
        return verify_volcengine_services(settings)
    except Exception:
        _print_configuration_failure(elapsed_ms=(time.perf_counter() - started) * 1000)
        return 1


def _embedding_configuration_state(settings: Settings) -> str:
    provider = settings.embedding_provider.strip().lower()
    if provider not in _VOLCENGINE_COMPATIBLE_PROVIDERS or not settings.embedding_api_key.strip():
        return "skip"
    if not settings.embedding_base_url.strip() or not settings.embedding_model.strip():
        return "incomplete"
    return "configured"


def _vision_configuration_state(settings: Settings) -> str:
    provider = settings.vision_provider.strip().lower()
    if not settings.vision_enabled:
        return "skip"
    if provider not in _VOLCENGINE_COMPATIBLE_PROVIDERS:
        return "unsupported"
    if not settings.vision_api_key.strip():
        return "skip"
    if not settings.vision_base_url.strip() or not settings.vision_model_id.strip():
        return "incomplete"
    return "configured"


def _verify_embedding(settings: Settings, diagnostic: Mapping[str, object]) -> bool:
    started = time.perf_counter()
    try:
        vectors = create_embedding(settings).embed_texts([_EMBEDDING_SMOKE_TEXT])
        if len(vectors) != 1 or not vectors[0]:
            raise ValueError("Embedding smoke must return one non-empty vector.")
        dimension = len(vectors[0])
    except Exception:
        _print_status(
            "FAIL",
            "Embedding",
            diagnostic,
            elapsed_ms=(time.perf_counter() - started) * 1000,
        )
        return False

    _print_status(
        "PASS",
        "Embedding",
        diagnostic,
        elapsed_ms=(time.perf_counter() - started) * 1000,
        metric_name="vector_dimension",
        metric_value=dimension,
    )
    return True


def _verify_vision(settings: Settings, diagnostic: Mapping[str, object]) -> bool:
    started = time.perf_counter()
    try:
        captioner = create_vision_captioner(settings)
        if captioner is None:
            raise ValueError("Vision captioner is unavailable.")
        caption = captioner.caption_image(_build_small_png(), "image/png")
        if not isinstance(caption, str) or not caption.strip():
            raise ValueError("Vision smoke must return a non-empty caption.")
        caption_chars = len(caption.strip())
    except Exception:
        _print_status(
            "FAIL",
            "Vision",
            diagnostic,
            elapsed_ms=(time.perf_counter() - started) * 1000,
        )
        return False

    _print_status(
        "PASS",
        "Vision",
        diagnostic,
        elapsed_ms=(time.perf_counter() - started) * 1000,
        metric_name="caption_chars",
        metric_value=caption_chars,
    )
    return True


def _print_status(
    status: str,
    service: str,
    diagnostic: Mapping[str, object],
    *,
    elapsed_ms: float,
    metric_name: str | None = None,
    metric_value: int | None = None,
    reason: str | None = None,
) -> None:
    parts = [
        f"{status}: {service}",
        f"provider={_safe_field(diagnostic.get('provider'))}",
        f"model={_safe_field(diagnostic.get('model'))}",
        f"host={_safe_host(diagnostic.get('url'))}",
    ]
    if metric_name is not None and metric_value is not None:
        parts.append(f"{metric_name}={metric_value}")
    if reason is not None:
        parts.append(f"reason={reason}")
    parts.append(f"elapsed_ms={elapsed_ms:.3f}")
    print(" ".join(parts))


def _print_configuration_failure(*, elapsed_ms: float) -> None:
    print(f"FAIL: Configuration reason=invalid_configuration elapsed_ms={elapsed_ms:.3f}")


def _diagnostic_builder():
    global build_safe_diagnostic
    if build_safe_diagnostic is not None:
        return build_safe_diagnostic
    module_path = Path(__file__).resolve().with_name("check_external_config.py")
    spec = importlib.util.spec_from_file_location(
        "_agent_mini_adjacent_check_external_config",
        module_path,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Adjacent diagnostic module is unavailable.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    build_safe_diagnostic = module.build_safe_diagnostic
    return build_safe_diagnostic


def _section(value: Mapping[str, object], name: str) -> Mapping[str, object]:
    section = value.get(name)
    return section if isinstance(section, Mapping) else {}


def _safe_host(value: object) -> str:
    if not isinstance(value, Mapping):
        return "none"
    return _safe_field(value.get("host"))


def _safe_field(value: object) -> str:
    normalized = " ".join(str(value or "").split())
    return normalized[:160] if normalized else "none"


def _build_small_png() -> bytes:
    width = 32
    height = 32
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + (b"\x60\x78\x90" * width)
    pixels = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(pixels))
        + _png_chunk(b"IEND", b"")
    )


def _png_chunk(kind: bytes, content: bytes) -> bytes:
    checksum = zlib.crc32(kind + content) & 0xFFFFFFFF
    return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", checksum)


if __name__ == "__main__":
    raise SystemExit(main())
