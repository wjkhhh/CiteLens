# 功能：读取固定候选 A/B 报告并生成可审计的财务 reranker 上线验收结论。
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent_mini.evaluation.reranker_acceptance import assess_reranker_bakeoff
from agent_mini.runtime_config import json_for_stdout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Assess a finance reranker bakeoff report.")
    parser.add_argument("--report", required=True)
    parser.add_argument("--output", default=None)
    parser.add_argument("--current-threshold", required=True, type=float)
    parser.add_argument("--max-p95-ms", type=float, default=3000.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        source = json.loads(Path(args.report).read_text(encoding="utf-8"))
        if not isinstance(source, dict):
            raise ValueError("Bakeoff report must be a mapping.")
        assessment = assess_reranker_bakeoff(
            source,
            current_threshold=args.current_threshold,
            max_p95_ms=args.max_p95_ms,
        )
        if args.output:
            _write_json(args.output, assessment)
    except Exception as exc:
        print(
            json_for_stdout(
                {
                    "status": "fail",
                    "reason": "finance_reranker_acceptance_failed",
                    "error": exc.__class__.__name__,
                }
            )
        )
        return 1
    print(
        json_for_stdout(
            {
                "status": "ok",
                "output": args.output,
                "accepted_strategies": assessment["accepted_strategies"],
            }
        )
    )
    return 0


def _write_json(path: str | Path, payload: dict) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)


if __name__ == "__main__":
    raise SystemExit(main())
