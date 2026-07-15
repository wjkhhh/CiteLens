# 功能：验证文件 SHA256 指纹和 SQLite 摄取历史的幂等判定行为。
from dataclasses import replace
from pathlib import Path

from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore, compute_file_sha256


def test_compute_file_sha256_is_stable(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("hello rag\n", encoding="utf-8")

    first_hash = compute_file_sha256(sample)
    second_hash = compute_file_sha256(sample)

    assert first_hash == second_hash
    assert len(first_hash) == 64


def test_successful_record_allows_skip(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("same content", encoding="utf-8")
    store = SQLiteFileIntegrityStore(tmp_path / "ingestion_history.db")

    file_hash = compute_file_sha256(sample)
    assert store.should_skip(file_hash) is False

    store.mark_success(sample, file_hash=file_hash, chunk_count=3)

    assert store.should_skip(file_hash) is True
    record = store.get_record(file_hash)
    assert record is not None
    assert record.status == "success"
    assert record.chunk_count == 3
    assert record.file_path == str(sample)


def test_failed_record_does_not_skip_and_can_be_replaced(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("content", encoding="utf-8")
    store = SQLiteFileIntegrityStore(tmp_path / "ingestion_history.db")

    file_hash = compute_file_sha256(sample)
    store.mark_failed(sample, file_hash=file_hash, error_msg="parse failed")

    assert store.should_skip(file_hash) is False
    assert store.get_record(file_hash).status == "failed"

    store.mark_success(sample, file_hash=file_hash, chunk_count=1)

    assert store.should_skip(file_hash) is True
    record = store.get_record(file_hash)
    assert record.status == "success"
    assert record.error_msg is None


def test_restore_record_restores_exact_captured_history(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("content", encoding="utf-8")
    store = SQLiteFileIntegrityStore(tmp_path / "ingestion_history.db")

    file_hash = compute_file_sha256(sample)
    captured = replace(
        store.mark_success(sample, file_hash=file_hash, chunk_count=3),
        processed_at="2001-02-03 04:05:06",
    )
    store.mark_failed(sample, file_hash=file_hash, error_msg="new failure")

    restored = store.restore_record(captured)

    assert restored == captured
    assert store.get_record(file_hash) == captured
