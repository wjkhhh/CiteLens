# 功能：显式运行真实视觉 Caption 的九图工程质量、延迟和 usage 基线。
from __future__ import annotations

import argparse
from pathlib import Path

from agent_mini.runtime_config import harden_third_party_dotenv, json_for_stdout

harden_third_party_dotenv()

from agent_mini.config import Settings  # noqa: E402
from agent_mini.evaluation.vision_caption import (  # noqa: E402
    DEFAULT_VISION_BASELINE_CASES,
    evaluate_vision_caption_baseline,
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        load_external_env_file(Path(args.env_file))
        settings = Settings.load(args.settings)
        captioner = create_vision_captioner(settings)
        if captioner is None or not hasattr(captioner, "caption_image_with_usage"):
            raise ValueError("Vision caption baseline requires an enabled compatible provider.")
        result = evaluate_vision_caption_baseline(
            source_dir=Path(args.source_dir),
            cases=DEFAULT_VISION_BASELINE_CASES,
            extractor=PyMuPdfImageExtractor(),
            captioner=captioner,
        )
    except Exception:
        print(json_for_stdout({"status": "fail", "reason": "vision_baseline_failed"}))
        return 1
    print(json_for_stdout(result.to_dict()))
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
