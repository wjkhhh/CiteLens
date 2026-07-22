# 功能：验证 Windows 临时 SQLite 目录的可重试清理行为。
from __future__ import annotations

import shutil

from agent_mini.ingestion.temp_cleanup import remove_tree_with_retry


def test_remove_tree_retries_permission_error_until_cleanup_succeeds(tmp_path, monkeypatch):
    target = tmp_path / "locked"
    target.mkdir()
    (target / "history.sqlite3").write_text("data", encoding="utf-8")
    real_rmtree = shutil.rmtree
    calls = 0

    def temporarily_locked(path):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise PermissionError("SQLite file is still locked")
        real_rmtree(path)

    monkeypatch.setattr("agent_mini.ingestion.temp_cleanup.shutil.rmtree", temporarily_locked)

    remove_tree_with_retry(target, attempts=3, delay_seconds=0)

    assert calls == 3
    assert not target.exists()
