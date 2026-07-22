# 功能：计算文件内容指纹，并用 SQLite 记录摄取历史以支持幂等处理。
"""File integrity checks and ingestion history persistence."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

VALID_STATUSES = {"success", "failed", "processing"}


@dataclass(frozen=True)
class IngestionRecord:
    file_hash: str
    file_path: str
    file_size: int
    status: str
    processed_at: str
    error_msg: str | None = None
    chunk_count: int | None = None


def compute_file_sha256(path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
    file_path = Path(path)
    digest = hashlib.sha256()

    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)

    return digest.hexdigest()


class SQLiteFileIntegrityStore:
    """Stores file ingestion status in a local SQLite database."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def should_skip(self, file_hash: str) -> bool:
        record = self.get_record(file_hash)
        return record is not None and record.status == "success"

    def get_record(self, file_hash: str) -> IngestionRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT file_hash, file_path, file_size, status, processed_at, error_msg, chunk_count
                FROM ingestion_history
                WHERE file_hash = ?
                """,
                (file_hash,),
            ).fetchone()

        if row is None:
            return None

        return IngestionRecord(
            file_hash=str(row["file_hash"]),
            file_path=str(row["file_path"]),
            file_size=int(row["file_size"]),
            status=str(row["status"]),
            processed_at=str(row["processed_at"]),
            error_msg=row["error_msg"],
            chunk_count=row["chunk_count"],
        )

    def mark_processing(self, path: str | Path, *, file_hash: str | None = None) -> IngestionRecord:
        return self._upsert(path, status="processing", file_hash=file_hash)

    def mark_success(
        self,
        path: str | Path,
        *,
        file_hash: str | None = None,
        chunk_count: int | None = None,
    ) -> IngestionRecord:
        return self._upsert(path, status="success", file_hash=file_hash, chunk_count=chunk_count)

    def mark_failed(
        self,
        path: str | Path,
        *,
        file_hash: str | None = None,
        error_msg: str | None = None,
    ) -> IngestionRecord:
        return self._upsert(path, status="failed", file_hash=file_hash, error_msg=error_msg)

    def restore_record(self, record: IngestionRecord) -> IngestionRecord:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO ingestion_history (
                    file_hash, file_path, file_size, status, processed_at, error_msg, chunk_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_hash) DO UPDATE SET
                    file_path = excluded.file_path,
                    file_size = excluded.file_size,
                    status = excluded.status,
                    processed_at = excluded.processed_at,
                    error_msg = excluded.error_msg,
                    chunk_count = excluded.chunk_count
                """,
                (
                    record.file_hash,
                    record.file_path,
                    record.file_size,
                    record.status,
                    record.processed_at,
                    record.error_msg,
                    record.chunk_count,
                ),
            )
            connection.commit()

        restored = self.get_record(record.file_hash)
        if restored is None:
            raise RuntimeError("Failed to read ingestion record after restore.")
        return restored

    def remove_record(self, file_hash: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM ingestion_history WHERE file_hash = ?",
                (file_hash,),
            )
            connection.commit()
        return cursor.rowcount > 0

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS ingestion_history (
                    file_hash TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('success', 'failed', 'processing')),
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    error_msg TEXT,
                    chunk_count INTEGER
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_ingestion_status ON ingestion_history(status)"
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_ingestion_processed_at
                ON ingestion_history(processed_at)
                """
            )
            connection.commit()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def _upsert(
        self,
        path: str | Path,
        *,
        status: str,
        file_hash: str | None = None,
        error_msg: str | None = None,
        chunk_count: int | None = None,
    ) -> IngestionRecord:
        if status not in VALID_STATUSES:
            raise ValueError(f"Unsupported ingestion status: {status}")

        file_path = Path(path)
        resolved_hash = file_hash or compute_file_sha256(file_path)
        file_size = file_path.stat().st_size

        if status == "success":
            error_msg = None

        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO ingestion_history (
                    file_hash, file_path, file_size, status, processed_at, error_msg, chunk_count
                )
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
                ON CONFLICT(file_hash) DO UPDATE SET
                    file_path = excluded.file_path,
                    file_size = excluded.file_size,
                    status = excluded.status,
                    processed_at = CURRENT_TIMESTAMP,
                    error_msg = excluded.error_msg,
                    chunk_count = excluded.chunk_count
                """,
                (
                    resolved_hash,
                    str(file_path),
                    file_size,
                    status,
                    error_msg,
                    chunk_count,
                ),
            )
            connection.commit()

        record = self.get_record(resolved_hash)
        if record is None:
            raise RuntimeError("Failed to read ingestion record after upsert.")
        return record
