# 功能：验证真实 PDF fallback 冒烟脚本的跳过和成功出口。
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verify_real_pdf_fallback.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_real_pdf_fallback_for_tests", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("missing_dependency", ["markitdown", "pymupdf"])
def test_main_skips_with_install_hint_when_pdf_dependency_is_missing(
    monkeypatch, capsys, missing_dependency
):
    module = _load_script_module()
    monkeypatch.setattr(
        module.importlib.util,
        "find_spec",
        lambda dependency: None if dependency == missing_dependency else object(),
    )

    assert module.main([]) == 0
    output = capsys.readouterr().out
    assert "SKIP: Real PDF fallback" in output
    assert "agent-mini[pdf]" in output


def test_main_reports_pass_for_injected_verification(monkeypatch, capsys):
    module = _load_script_module()
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(
        module,
        "verify_real_pdf_fallback",
        lambda: module.RealPdfFallbackResult(
            page_count=2,
            parser="pymupdf",
            fallback_used=True,
            quality_acceptable=True,
        ),
    )

    assert module.main([]) == 0
    output = capsys.readouterr().out
    assert "PASS: Real PDF fallback" in output
    assert "parser='pymupdf' pages=2 fallback=True quality=True" in output


def test_main_reports_failure_for_verification_error(monkeypatch, capsys):
    module = _load_script_module()
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _: object())

    def fail_verification():
        raise RuntimeError("verification failed")

    monkeypatch.setattr(module, "verify_real_pdf_fallback", fail_verification)

    assert module.main([]) == 1
    output = capsys.readouterr().out
    assert "FAIL: Real PDF fallback" in output
    assert "verification failed" in output
