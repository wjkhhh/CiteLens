# 功能：验证阶段 C 摄取命令行入口可以被项目 Python 正常加载。
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "ingest.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("runtime_ingest", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ingest_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "scripts/ingest.py", "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "--path" in result.stdout
    assert "--collection" in result.stdout
    assert "--env-file" in result.stdout


def test_ingest_cli_loads_explicit_env_before_creating_pipeline(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    """入口绕过安全 env 加载器时，本测试必须失败。"""
    module = _load_script()
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: ingest-runtime\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=ingest-secret\n", encoding="utf-8")
    captured: dict[str, str] = {}

    class FakeResult:
        def to_dict(self) -> dict[str, bool]:
            return {"ok": True}

    class FakePipeline:
        def run(self, _path: Path, *, collection: str) -> FakeResult:
            captured["collection"] = collection
            return FakeResult()

    def fake_create_pipeline(settings):
        captured["api_key"] = settings.embedding_api_key
        return FakePipeline()

    monkeypatch.setattr(module, "create_ingestion_pipeline", fake_create_pipeline)

    exit_code = module.main(
        [
            "--path",
            str(tmp_path / "sample.pdf"),
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert captured == {"api_key": "ingest-secret", "collection": "default"}
    assert '"ok": true' in capsys.readouterr().out
