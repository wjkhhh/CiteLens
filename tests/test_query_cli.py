# 功能：验证阶段 D 查询命令行入口可以被项目 Python 正常加载。
from __future__ import annotations

import subprocess
import sys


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
