# 功能：验证财务校准集准备命令可从本地 golden 生成受控 JSONL。
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "prepare_finance_calibration.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("prepare_finance_calibration", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_source(path: Path) -> None:
    rows = [
        "What is FY2018 capital expenditure for 3M?",
        "What is year end FY2018 net PPNE for 3M?",
        "Is 3M a capital-intensive business based on FY2022 data?",
        "What drove operating margin change as of FY2022 for 3M?",
        "Excluding M&A, which segment dragged down growth in 2022?",
    ]
    payloads = [
        {
            "query": query,
            "expected_chunk_ids": [],
            "expected_sources": [f"source-{index}.pdf"],
            "expected_evidence_texts": [f"evidence-{index}"],
            "expected_pages": [index + 1],
            "expected_answerable": True,
            "collection": "public-financebench",
        }
        for index, query in enumerate(rows)
    ]
    path.write_text(
        "\n".join(json.dumps(payload, ensure_ascii=False) for payload in payloads) + "\n",
        encoding="utf-8",
    )


def test_cli_generates_balanced_calibration_file(tmp_path, capsys):
    module = _load_script()
    source = tmp_path / "retrieval-golden.jsonl"
    output = tmp_path / "calibration-golden.jsonl"
    _write_source(source)

    exit_code = module.main(["--source", str(source), "--output", str(output)])

    summary = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert summary == {
        "status": "ok",
        "case_count": 20,
        "positive_count": 10,
        "negative_count": 10,
        "output": str(output),
    }
    assert len(output.read_text(encoding="utf-8").splitlines()) == 20


def test_cli_redacts_source_errors(tmp_path, capsys):
    module = _load_script()

    exit_code = module.main(
        ["--source", str(tmp_path / "missing.jsonl"), "--output", str(tmp_path / "out.jsonl")]
    )

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert payload == {
        "status": "fail",
        "reason": "finance_calibration_failed",
        "error": "FileNotFoundError",
    }
