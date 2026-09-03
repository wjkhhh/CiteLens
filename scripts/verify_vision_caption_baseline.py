# 功能：显式运行真实视觉 Caption 的九图工程质量、延迟和 usage 基线。
from __future__ import annotations

import argparse
import re
from pathlib import Path

from agent_mini.runtime_config import harden_third_party_dotenv, json_for_stdout

harden_third_party_dotenv()

from agent_mini.config import Settings  # noqa: E402
from agent_mini.evaluation.vision_caption import (  # noqa: E402
    DEFAULT_VISION_BASELINE_CASES,
    evaluate_vision_caption_baseline,
    load_vision_golden_cases,
)
from agent_mini.external_config import load_external_env_file  # noqa: E402
from agent_mini.ingestion.pdf_images import PyMuPdfImageExtractor  # noqa: E402
from agent_mini.providers import create_vision_captioner  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the explicit nine-image vision caption engineering baseline."
    )
    parser.add_argument("--source-dir", required=True, help="Directory containing fixture PDFs.")
    parser.add_argument("--settings", required=True, help="Explicit settings YAML path.")
    parser.add_argument("--env-file", required=True, help="Explicit allowlisted .env path.")
    parser.add_argument("--golden", help="Optional external vision golden JSONL path.")
    parser.add_argument("--model", help="Optional model override for this baseline run.")
    parser.add_argument("--prompt-file", help="Optional UTF-8 caption prompt file.")
    parser.add_argument("--label", default="default", help="Safe A/B variant label.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", args.label):
            raise ValueError("Variant label contains unsupported characters.")
        load_external_env_file(Path(args.env_file))
        settings = Settings.load(args.settings)
        source_dir = Path(args.source_dir)
        cases = (
            load_vision_golden_cases(Path(args.golden), source_dir=source_dir)
            if args.golden
            else DEFAULT_VISION_BASELINE_CASES
        )
        caption_prompt = None
        if args.prompt_file:
            caption_prompt = Path(args.prompt_file).read_text(encoding="utf-8").strip()
            if not caption_prompt:
                raise ValueError("Caption prompt file must not be empty.")
        if args.model or caption_prompt is not None:
            captioner = create_vision_captioner(
                settings,
                model=args.model,
                caption_prompt=caption_prompt,
            )
        else:
            captioner = create_vision_captioner(settings)
        if captioner is None or not hasattr(captioner, "caption_image_with_usage"):
            raise ValueError("Vision caption baseline requires an enabled compatible provider.")
        result = evaluate_vision_caption_baseline(
            source_dir=source_dir,
            cases=cases,
            extractor=PyMuPdfImageExtractor(),
            captioner=captioner,
        )
    except Exception:
        print(json_for_stdout({"status": "fail", "reason": "vision_baseline_failed"}))
        return 1
    output = result.to_dict()
    if args.golden or args.model or args.prompt_file or args.label != "default":
        output["variant"] = {
            "label": args.label,
            "model": args.model or settings.vision_model_id,
        }
    print(json_for_stdout(output))
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
