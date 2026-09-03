# 功能：验证阶段 D 查询命令行入口可以被项目 Python 正常加载。
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "query.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("runtime_query", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_query_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "scripts/query.py", "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "--query" in result.stdout
    assert "--collection" in result.stdout
    assert "--env-file" in result.stdout


def test_query_cli_loads_explicit_env_before_creating_pipeline(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    """查询入口先构造 Settings、后加载 env 时，本测试必须失败。"""
    module = _load_script()
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: query-runtime\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=query-secret\n", encoding="utf-8")
    captured: dict[str, object] = {}

    class FakeResponse:
        def to_dict(self) -> dict[str, bool]:
            return {"ok": True}

    class FakePipeline:
        def query(self, query: str, *, top_k: int, collection: str) -> FakeResponse:
            captured.update(query=query, top_k=top_k, collection=collection)
            return FakeResponse()

    def fake_create_pipeline(settings):
        captured["api_key"] = settings.embedding_api_key
        return FakePipeline()

    monkeypatch.setattr(module, "create_retrieval_pipeline", fake_create_pipeline)

    exit_code = module.main(
        [
            "--query",
            "runtime config",
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert captured == {
        "api_key": "query-secret",
        "query": "runtime config",
        "top_k": 5,
        "collection": "default",
    }
    assert '"ok": true' in capsys.readouterr().out


def test_query_cli_waits_for_warmable_reranker_before_one_shot_query(
    tmp_path,
    monkeypatch,
) -> None:
    """一次性进程未等待后台预热时，CrossEncoder 永远只会回退到 RRF。"""
    module = _load_script()
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: query-warmup\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("# no external providers\n", encoding="utf-8")
    events: list[object] = []

    class FakeReranker:
        def warm_up(self, *, wait: bool, retry_failed: bool = False) -> str:
            events.append(("warm_up", wait, retry_failed))
            return "ready"

    class FakeResponse:
        def to_dict(self) -> dict[str, bool]:
            return {"ok": True}

    class FakePipeline:
        reranker = FakeReranker()

        def query(self, query: str, *, top_k: int, collection: str) -> FakeResponse:
            events.append(("query", query, top_k, collection))
            return FakeResponse()

    monkeypatch.setattr(module, "create_retrieval_pipeline", lambda _settings: FakePipeline())

    exit_code = module.main(
        [
            "--query",
            "warm reranker",
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert events == [
        ("warm_up", True, True),
        ("query", "warm reranker", 5, "default"),
    ]
