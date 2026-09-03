# 功能：验证公开 PDF 基准准备命令行的参数边界和可读输出。
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "prepare_public_benchmark.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("prepare_public_benchmark", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_list_prints_machine_readable_catalog(capsys: pytest.CaptureFixture[str]) -> None:
    module = _load_script()

    assert module.main(["list"]) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "ok"
    assert [item["name"] for item in output["datasets"]] == [
        "financebench",
        "mmlongbench-doc",
        "olmocr-bench",
    ]


def test_fetch_requires_positive_limit_and_explicit_size_cap() -> None:
    module = _load_script()
    parser = module.build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["fetch", "--dataset", "financebench", "--limit", "1"])
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "fetch",
                "--dataset",
                "financebench",
                "--limit",
                "0",
                "--max-total-mb",
                "10",
                "--output-dir",
                "data/benchmarks/financebench",
            ]
        )
