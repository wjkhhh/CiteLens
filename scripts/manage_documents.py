# 功能：提供 DocumentManager 的本地命令行入口，用于索引检查、删除、重建和修复。
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from typing import Any

from agent_mini.config import Settings
from agent_mini.ingestion.document_manager import (
    DocumentManagerError,
    ReconcileReport,
    RepairReport,
)
from agent_mini.providers import create_document_manager


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage indexed documents across local stores.")
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    reconcile = subparsers.add_parser(
        "reconcile",
        help="Report missing vector or BM25 records listed in the index manifest.",
    )
    reconcile.add_argument(
        "--fail-on-drift",
        action="store_true",
        help="Return exit code 2 when reconcile finds missing records.",
    )
    reconcile.add_argument(
        "--repair",
        action="store_true",
        help="Rebuild sources with missing records or duplicate manifests.",
    )

    delete_by_source = subparsers.add_parser(
        "delete-by-source",
        help="Delete one indexed document by source path and collection.",
    )
    delete_by_source.add_argument("--source", required=True, help="Original source path.")
    delete_by_source.add_argument("--collection", default=None, help="Collection name.")

    rebuild_by_source = subparsers.add_parser(
        "rebuild-by-source",
        help="Rebuild one indexed document by source path and collection.",
    )
    rebuild_by_source.add_argument("--source", required=True, help="Original source path.")
    rebuild_by_source.add_argument("--collection", default=None, help="Collection name.")

    subparsers.add_parser(
        "recover",
        help="Restore interrupted ingestion transactions recorded in the local WAL.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.load(args.settings)
    manager = create_document_manager(settings)

    if args.command == "reconcile":
        try:
            return _run_reconcile(manager, args)
        except DocumentManagerError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    if args.command == "recover":
        recovered = manager.recover_pending_transactions()
        print(
            json.dumps(
                {
                    "recovered": [
                        {
                            "transaction_id": item.transaction_id,
                            "source_path": item.source_path,
                            "collection": item.collection,
                        }
                        for item in recovered
                    ]
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.command == "delete-by-source":
        collection = args.collection or settings.default_collection
        result = manager.delete_by_source(args.source, collection=collection)
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return 0

    if args.command == "rebuild-by-source":
        collection = args.collection or settings.default_collection
        result = manager.rebuild_by_source(args.source, collection=collection)
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return 0

    raise ValueError(f"Unsupported command: {args.command}")


def _run_reconcile(manager, args: Any) -> int:
    if args.repair:
        report = manager.repair()
        payload = _repair_payload(report)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if not payload["after"]["consistent"] or any(
            result.status != "rebuilt" for result in report.results
        ):
            return 2
        return 0

    report = manager.reconcile()
    payload = _reconcile_payload(report)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.fail_on_drift and not payload["consistent"]:
        return 2
    return 0


def _reconcile_payload(report: ReconcileReport) -> dict[str, Any]:
    payload = asdict(report)
    payload["consistent"] = not (
        report.missing_vector_ids or report.missing_bm25_ids or report.duplicate_source_manifests
    )
    return payload


def _repair_payload(report: RepairReport) -> dict[str, Any]:
    payload = asdict(report)
    payload["before"] = _reconcile_payload(report.before)
    payload["after"] = _reconcile_payload(report.after)
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
