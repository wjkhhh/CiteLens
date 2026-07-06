# 功能：验证阶段 C 摄取命令行入口可以被项目 Python 正常加载。
from __future__ import annotations

import subprocess
import sys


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
