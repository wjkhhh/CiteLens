# 功能：验证财务 reranker 验收报告 CLI 的成功输出和脱敏失败输出。
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "assess_finance_rerankers.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("assess_finance_rerankers", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_writes_acceptance_report(tmp_path, monkeypatch, capsys):
    module = _load_script()
    source = tmp_path / "bakeoff.json"
    output = tmp_path / "acceptance.json"
    source.write_text(json.dumps({"strategies": []}), encoding="utf-8")
    monkeypatch.setattr(
        module,
        "assess_reranker_bakeoff",
        lambda *args, **kwargs: {
            "status": "ok",
            "strategies": [],
            "accepted_strategies": [],
        },
    )

    result = module.main(
        ["--report", str(source), "--output", str(output), "--current-threshold", "-3.0"]
    )

    assert result == 0
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "ok"
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
        "output": str(output),
        "accepted_strategies": [],
    }


def test_cli_redacts_report_read_failure(tmp_path, capsys):
    module = _load_script()

    result = module.main(
        [
            "--report",
            str(tmp_path / "private-name.json"),
            "--current-threshold",
            "-3.0",
        ]
    )

    assert result == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "fail",
        "reason": "finance_reranker_acceptance_failed",
        "error": "FileNotFoundError",
    }
