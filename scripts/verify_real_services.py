# 功能：按需加载本地 env 文件并验证 DashScope、Qdrant、DeepSeek 等真实服务连通性。
from __future__ import annotations

import argparse
import os
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.core.types import ChunkRecord
from agent_mini.providers import create_embedding, create_llm, create_vector_store

SMOKE_COLLECTION = "agent-mini-smoke"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify optional real provider services.")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional .env file to load before verification.",
    )
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument("--skip-embedding", action="store_true", help="Skip embedding smoke.")
    parser.add_argument("--skip-qdrant", action="store_true", help="Skip Qdrant smoke.")
    parser.add_argument("--skip-llm", action="store_true", help="Skip LLM smoke.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.env_file:
        _load_env_file(Path(args.env_file))
    settings = Settings.load(args.settings)

    failures = 0
    vector: list[float] | None = None
    if not args.skip_embedding:
        ok, vector = _verify_embedding(settings)
        failures += 0 if ok else 1
    if not args.skip_qdrant:
        ok = _verify_qdrant(settings, vector)
        failures += 0 if ok else 1
    if not args.skip_llm:
        ok = _verify_llm(settings)
        failures += 0 if ok else 1

    return 1 if failures else 0


def _verify_embedding(settings: Settings) -> tuple[bool, list[float] | None]:
    if settings.embedding_provider.lower() not in {
        "dashscope",
        "openai_compatible",
        "openai-compatible",
    }:
        _skip("Embedding", f"provider is {settings.embedding_provider!r}")
        return True, None
    try:
        embedding = create_embedding(settings)
        vectors = embedding.embed_texts(["agent-mini real provider smoke"])
    except Exception as exc:
        _fail("Embedding", exc)
        return False, None
    vector = vectors[0]
    _pass("Embedding", f"returned dimension {len(vector)}")
    return True, vector


def _verify_qdrant(settings: Settings, vector: list[float] | None) -> bool:
    if settings.vector_store_provider.lower() != "qdrant":
        _skip("Qdrant", f"provider is {settings.vector_store_provider!r}")
        return True
    probe_vector = vector or [0.01] * settings.qdrant_vector_size
    try:
        store = create_vector_store(settings)
        if hasattr(store, "ensure_collection"):
            store.ensure_collection()
        record = ChunkRecord(
            chunk_id="agent-mini-smoke-real-provider",
            text="agent-mini smoke record",
            metadata={"collection": SMOKE_COLLECTION, "source": "real-provider-smoke"},
            embedding=probe_vector,
            embedding_model=settings.embedding_model or settings.embedding_provider,
            embedding_dim=len(probe_vector),
        )
        store.upsert([record])
        results = store.query(probe_vector, top_k=1, filters={"collection": SMOKE_COLLECTION})
        if not results:
            raise RuntimeError("Qdrant query returned no smoke result.")
        store.delete_by_metadata({"collection": SMOKE_COLLECTION})
    except Exception as exc:
        _fail("Qdrant", exc)
        return False
    _pass("Qdrant", f"upsert/query/delete succeeded in collection {settings.qdrant_collection!r}")
    return True


def _verify_llm(settings: Settings) -> bool:
    if settings.llm_provider.lower() not in {"deepseek", "openai_compatible", "openai-compatible"}:
        _skip("LLM", f"provider is {settings.llm_provider!r}")
        return True
    try:
        llm = create_llm(settings)
        output = llm.generate("Reply with a short OK.", system_prompt="You are a smoke test.")
        if not output.strip():
            raise RuntimeError("LLM returned empty output.")
    except Exception as exc:
        _fail("LLM", exc)
        return False
    _pass("LLM", f"returned {len(output.strip())} characters")
    return True


def _load_env_file(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ[key] = value


def _pass(name: str, detail: str) -> None:
    print(f"PASS: {name} - {detail}")


def _skip(name: str, reason: str) -> None:
    print(f"SKIP: {name} - {reason}")


def _fail(name: str, exc: Exception) -> None:
    print(f"FAIL: {name} - {exc.__class__.__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
