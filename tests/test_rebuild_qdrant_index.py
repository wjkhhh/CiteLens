# 功能：验证 Qdrant 安全迁移命令拒绝覆盖目标并独占创建新 collection。
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.libs.http import JsonHttpError

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "rebuild_qdrant_index.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("rebuild_qdrant_index", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Http:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def request_json(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.error:
            raise self.error
        return self.response or {"result": True}


class _Target:
    _collection_ready = False


class _Bm25:
    def count(self):
        return 0


class _Manifests:
    def list_all(self):
        return []


def _settings(**overrides):
    values = {
        "default_collection": "finance",
        "vector_store_provider": "qdrant",
        "qdrant_url": "http://localhost:6333",
        "qdrant_collection": "target",
        "qdrant_vector_size": 2,
    }
    values.update(overrides)
    return Settings(**values)


def test_target_collection_must_not_exist():
    module = _load_script()
    missing = _Http(error=JsonHttpError(reason="http_error", host="localhost", status_code=404))

    module.ensure_target_collection_absent(_settings(), http=missing)

    try:
        module.ensure_target_collection_absent(_settings(), http=_Http())
    except ValueError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("existing target collection must be rejected")


def test_exclusive_create_uses_direct_put_and_propagates_conflict():
    module = _load_script()
    http = _Http()
    module.create_target_collection_exclusively(_settings(), http=http)
    assert http.calls[0][0] == "PUT"
    assert http.calls[0][2]["payload"]["vectors"] == {"size": 2, "distance": "Cosine"}

    conflict = JsonHttpError(reason="http_error", host="localhost", status_code=409)
    try:
        module.create_target_collection_exclusively(_settings(), http=_Http(error=conflict))
    except JsonHttpError as exc:
        assert exc.status_code == 409
    else:
        raise AssertionError("exclusive create conflict must fail")


def test_cli_builds_storage_providers_and_returns_redacted_summary(monkeypatch, capsys):
    module = _load_script()
    settings = _settings()
    target = _Target()
    bm25 = _Bm25()
    manifests = _Manifests()
    monkeypatch.setattr(module, "load_runtime_settings", lambda *args, **kwargs: settings)
    monkeypatch.setattr(module, "ensure_target_collection_absent", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        module, "create_target_collection_exclusively", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(module, "create_vector_store", lambda value: target)
    monkeypatch.setattr(module, "create_bm25", lambda value: bm25)
    monkeypatch.setattr(module, "create_manifest_store", lambda value: manifests)
    received = {}

    def migrate(**kwargs):
        received.update(kwargs)
        return module.QdrantMigrationSummary(2, 2, 2, 1, 2)

    monkeypatch.setattr(module, "migrate_qdrant_index", migrate)

    result = module.main(["--source-collection", "source"])

    assert result == 0
    assert target._collection_ready is True
    assert received["target_store"] is target
    assert received["bm25"] is bm25
    assert received["manifest_store"] is manifests
    assert json.loads(capsys.readouterr().out)["target_count"] == 2


def test_cli_rejects_non_qdrant_target_without_leaking_details(monkeypatch, capsys):
    module = _load_script()
    monkeypatch.setattr(
        module,
        "load_runtime_settings",
        lambda *args, **kwargs: _settings(vector_store_provider="local_chroma"),
    )

    result = module.main(["--source-collection", "source"])

    assert result == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "fail",
        "reason": "qdrant_index_rebuild_failed",
        "error": "ValueError",
    }
