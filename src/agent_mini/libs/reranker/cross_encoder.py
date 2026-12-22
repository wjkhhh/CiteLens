# 功能：通过可选 sentence-transformers CrossEncoder 对检索候选执行本地精排。
"""Optional local Cross-Encoder reranker."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from agent_mini.core.types import RetrievalResult, TraceContext
from agent_mini.libs.reranker.base import BaseReranker


def resolve_local_cross_encoder_source(model_name: str) -> tuple[str, bool]:
    """优先解析本机已缓存的模型快照路径，避免 transformers 触发多余联网校验。"""
    if not model_name:
        return model_name, False
    if Path(model_name).exists():
        return model_name, True
    try:
        from huggingface_hub import snapshot_download

        snapshot_path = snapshot_download(model_name, local_files_only=True)
        if snapshot_path:
            return snapshot_path, True
    except Exception:
        pass
    return model_name, False


def _load_cross_encoder(model_name: str, max_length: int) -> Any:
    try:
        from sentence_transformers import CrossEncoder
    except ImportError as exc:
        raise RuntimeError(
            "Cross-Encoder reranking requires the agent-mini[rerank] extra."
        ) from exc
    resolved_source, is_local = resolve_local_cross_encoder_source(model_name)
    if is_local:
        return CrossEncoder(resolved_source, max_length=max_length, local_files_only=True)
    return CrossEncoder(resolved_source, max_length=max_length)


class RerankerWarmingUpError(RuntimeError):
    """Raised when local reranking is warming up in the background."""


class CrossEncoderReranker(BaseReranker):
    """Lazily warms up a local Cross-Encoder and ranks query-document pairs."""

    def __init__(
        self,
        *,
        model_name: str,
        max_length: int = 512,
        model: Any | None = None,
        loader: Callable[[str, int], Any] | None = None,
    ) -> None:
        if not model_name:
            raise ValueError("Cross-Encoder model_name is required.")
        if max_length < 1:
            raise ValueError("max_length must be greater than zero.")
        self.model_name = model_name
        self.max_length = max_length
        self._loader = loader or _load_cross_encoder
        self._model = model
        self._state_lock = threading.Lock()
        self._warmup_done = threading.Event()
        self._warmup_state = "ready" if model is not None else "idle"
        self._warmup_thread: threading.Thread | None = None
        self._warmup_error: Exception | None = None
        if model is not None:
            self._warmup_done.set()

    @property
    def warmup_state(self) -> str:
        with self._state_lock:
            return self._warmup_state

    def warm_up(self, *, wait: bool, retry_failed: bool = False) -> str:
        """Start background model loading and optionally wait for its completion."""
        with self._state_lock:
            should_start = self._warmup_state == "idle" or (
                self._warmup_state == "failed" and retry_failed
            )
            if should_start:
                self._warmup_error = None
                self._warmup_done.clear()
                self._warmup_state = "warming"
                self._warmup_thread = threading.Thread(
                    target=self._warm_up_in_background,
                    daemon=True,
                )
                self._warmup_thread.start()
            thread = self._warmup_thread

        if wait and thread is not None:
            thread.join()
        return self.warmup_state

    def rerank(
        self,
        query: str,
        candidates: list[RetrievalResult],
        trace: TraceContext | None = None,
    ) -> list[RetrievalResult]:
        del trace
        if not candidates:
            return []

        with self._state_lock:
            state = self._warmup_state
            model = self._model
            warmup_error = self._warmup_error

        if state == "idle":
            self.warm_up(wait=False)
            raise RerankerWarmingUpError("Cross-Encoder reranker is warming up.")
        if state == "warming":
            raise RerankerWarmingUpError("Cross-Encoder reranker is warming up.")
        if state == "failed":
            raise RuntimeError("Cross-Encoder warm-up failed.") from warmup_error
        if model is None:
            raise RuntimeError("Cross-Encoder warm-up completed without a model.")

        scores = model.predict([(query, candidate.text) for candidate in candidates])
        if len(scores) != len(candidates):
            raise ValueError("Cross-Encoder returned a score count that does not match candidates.")
        scored = [
            (index, replace(candidate, rerank_score=float(scores[index])))
            for index, candidate in enumerate(candidates)
        ]
        scored.sort(key=lambda item: (-float(item[1].rerank_score or 0.0), item[0]))
        return [candidate for _, candidate in scored]

    def _warm_up_in_background(self) -> None:
        try:
            model = self._loader(self.model_name, self.max_length)
        except Exception as exc:
            with self._state_lock:
                self._warmup_error = exc
                self._warmup_state = "failed"
                self._warmup_done.set()
            return

        with self._state_lock:
            self._model = model
            self._warmup_error = None
            self._warmup_state = "ready"
            self._warmup_done.set()
