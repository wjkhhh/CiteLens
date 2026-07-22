# 功能：在 Windows SQLite 文件短暂锁定时，以有限重试清理验证产生的临时目录。
from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def remove_tree_with_retry(
    path: str | Path,
    *,
    attempts: int = 10,
    delay_seconds: float = 0.2,
) -> None:
    """Deletes one temporary directory, retrying only transient file-lock errors."""

    if attempts < 1:
        raise ValueError("attempts must be at least 1")

    target = Path(path)
    for attempt in range(attempts):
        try:
            shutil.rmtree(target)
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay_seconds * (attempt + 1))
        else:
            return


@contextmanager
def temporary_directory_with_retry(
    *, prefix: str, attempts: int = 10, delay_seconds: float = 0.1
) -> Iterator[Path]:
    """Yields a temporary directory and removes it with Windows lock retries."""

    path = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield path
    finally:
        remove_tree_with_retry(path, attempts=attempts, delay_seconds=delay_seconds)
