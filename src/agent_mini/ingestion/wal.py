# 功能：以追加式 JSONL 写前日志持久化摄取事务快照，并提供待恢复事务读取能力。
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import uuid4

from agent_mini.core.types import ChunkRecord, IndexManifest
from agent_mini.ingestion.file_integrity import IngestionRecord
from agent_mini.ingestion.transaction import IngestionSnapshot


class IngestionWalError(RuntimeError):
    """Raised when the write-ahead log cannot be read safely."""


@dataclass(frozen=True)
class IngestionWalEntry:
    """One ingestion transaction that has not reached a terminal WAL state."""

    transaction_id: str
    source_path: str
    collection: str
    content_hash: str
    snapshot: IngestionSnapshot
    new_ids: list[str]
    new_manifest_id: str | None = None


class JsonlIngestionWal:
    """Append-only WAL with fsync before cross-store writes begin."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def begin(
        self,
        *,
        source_path: str,
        collection: str,
        content_hash: str,
        snapshot: IngestionSnapshot,
    ) -> IngestionWalEntry:
        entry = IngestionWalEntry(
            transaction_id=uuid4().hex,
            source_path=source_path,
            collection=collection,
            content_hash=content_hash,
            snapshot=snapshot,
            new_ids=[],
        )
        self._append({"event": "begin", "entry": _entry_to_dict(entry)})
        return entry

    def record_new_ids(self, transaction_id: str, new_ids: list[str]) -> None:
        self._append(
            {
                "event": "new_ids",
                "transaction_id": transaction_id,
                "new_ids": list(new_ids),
            }
        )

    def record_new_manifest(self, transaction_id: str, document_id: str) -> None:
        self._append(
            {
                "event": "new_manifest",
                "transaction_id": transaction_id,
                "document_id": document_id,
            }
        )

    def mark_committed(self, transaction_id: str) -> None:
        self._append({"event": "committed", "transaction_id": transaction_id})

    def mark_recovered(self, transaction_id: str) -> None:
        self._append({"event": "recovered", "transaction_id": transaction_id})

    def pending_entries(self) -> list[IngestionWalEntry]:
        raw_begins: dict[str, dict[str, object]] = {}
        new_ids_by_tx: dict[str, list[str]] = {}
        new_manifest_by_tx: dict[str, str] = {}
        terminal_ids: set[str] = set()
        for event in self._iter_events():
            kind = event.get("event")
            if kind == "begin":
                raw_entry = event.get("entry")
                if not isinstance(raw_entry, dict):
                    raise IngestionWalError("WAL begin event must contain an entry object.")
                tx_id = _required_string(raw_entry, "transaction_id")
                raw_begins[tx_id] = raw_entry
                new_ids_by_tx.pop(tx_id, None)
                new_manifest_by_tx.pop(tx_id, None)
            elif kind == "new_ids":
                transaction_id = _required_string(event, "transaction_id")
                if transaction_id not in raw_begins:
                    raise IngestionWalError("WAL recorded IDs before its begin event.")
                new_ids = event.get("new_ids")
                if not isinstance(new_ids, list) or not all(
                    isinstance(chunk_id, str) for chunk_id in new_ids
                ):
                    raise IngestionWalError("WAL new_ids must be a string list.")
                new_ids_by_tx[transaction_id] = list(new_ids)
            elif kind == "new_manifest":
                transaction_id = _required_string(event, "transaction_id")
                if transaction_id not in raw_begins:
                    raise IngestionWalError("WAL recorded a manifest before its begin event.")
                new_manifest_by_tx[transaction_id] = _required_string(event, "document_id")
            elif kind in {"committed", "recovered"}:
                tx_id = _required_string(event, "transaction_id")
                terminal_ids.add(tx_id)
                raw_begins.pop(tx_id, None)
                new_ids_by_tx.pop(tx_id, None)
                new_manifest_by_tx.pop(tx_id, None)
            else:
                raise IngestionWalError("WAL contains an unsupported event.")

        pending: list[IngestionWalEntry] = []
        for transaction_id in sorted(raw_begins):
            if transaction_id in terminal_ids:
                continue
            base = _entry_from_dict(raw_begins[transaction_id])
            pending.append(
                IngestionWalEntry(
                    transaction_id=base.transaction_id,
                    source_path=base.source_path,
                    collection=base.collection,
                    content_hash=base.content_hash,
                    snapshot=base.snapshot,
                    new_ids=new_ids_by_tx.get(transaction_id, []),
                    new_manifest_id=new_manifest_by_tx.get(transaction_id),
                )
            )
        return pending

    def _iter_events(self):
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, raw_line in enumerate(handle, 1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise IngestionWalError(f"WAL line {line_number} is invalid JSON.") from exc
                if not isinstance(event, dict):
                    raise IngestionWalError(f"WAL line {line_number} must be an object.")
                yield event

    def _append(self, event: dict[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())


def _entry_to_dict(entry: IngestionWalEntry) -> dict[str, object]:
    return {
        "transaction_id": entry.transaction_id,
        "source_path": entry.source_path,
        "collection": entry.collection,
        "content_hash": entry.content_hash,
        "snapshot": {
            "manifests": [manifest.to_dict() for manifest in entry.snapshot.manifests],
            "vector_records": [record.to_dict() for record in entry.snapshot.vector_records],
            "bm25_records": [record.to_dict() for record in entry.snapshot.bm25_records],
            "history_records": [asdict(record) for record in entry.snapshot.history_records],
        },
    }


def _entry_from_dict(value: object) -> IngestionWalEntry:
    if not isinstance(value, dict):
        raise IngestionWalError("WAL begin event must contain an entry object.")
    snapshot_value = value.get("snapshot")
    if not isinstance(snapshot_value, dict):
        raise IngestionWalError("WAL entry must contain a snapshot object.")
    return IngestionWalEntry(
        transaction_id=_required_string(value, "transaction_id"),
        source_path=_required_string(value, "source_path"),
        collection=_required_string(value, "collection"),
        content_hash=_required_string(value, "content_hash"),
        snapshot=IngestionSnapshot(
            manifests=[
                IndexManifest(**payload) for payload in _object_list(snapshot_value, "manifests")
            ],
            vector_records=[
                ChunkRecord(**payload) for payload in _object_list(snapshot_value, "vector_records")
            ],
            bm25_records=[
                ChunkRecord(**payload) for payload in _object_list(snapshot_value, "bm25_records")
            ],
            history_records=[
                IngestionRecord(**payload)
                for payload in _object_list(snapshot_value, "history_records")
            ],
        ),
        new_ids=[],
    )


def _object_list(value: dict[str, object], key: str) -> list[dict[str, object]]:
    raw_items = value.get(key, [])
    if not isinstance(raw_items, list) or not all(isinstance(item, dict) for item in raw_items):
        raise IngestionWalError(f"WAL snapshot {key} must be an object list.")
    return raw_items


def _required_string(value: dict[str, object], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str) or not result:
        raise IngestionWalError(f"WAL {key} must be a non-empty string.")
    return result
