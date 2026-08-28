# 验证统一验证脚本与离线构建配置的契约。

from __future__ import annotations

from pathlib import Path

import tomllib


ROOT = Path(__file__).resolve().parents[1]


def test_dev_extra_contains_local_build_backend_requirements() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    dev_dependencies = pyproject["project"]["optional-dependencies"]["dev"]

    assert "setuptools>=68" in dev_dependencies
    assert "wheel>=0.44" in dev_dependencies


def test_verify_build_is_non_isolated_and_keeps_failure_propagation() -> None:
    script = (ROOT / "scripts" / "verify.ps1").read_text(encoding="utf-8")

    assert 'Invoke-PythonModule "build" @("--no-isolation")' in script
    assert 'Invoke-Step "Build"' in script
    assert 'Write-Skip "python build module not installed; build unavailable."' in script
    assert "try" not in _build_step(script)


def test_verify_runs_e2e_by_default() -> None:
    script = (ROOT / "scripts" / "verify.ps1").read_text(encoding="utf-8")

    assert 'Invoke-PythonModule "pytest" @("tests/e2e")' in script
    assert "if (-not $SkipE2E)" in script


def _build_step(script: str) -> str:
    start = script.index('Invoke-Step "Build"')
    end = script.index('if (-not $SkipE2E)', start)
    return script[start:end]
