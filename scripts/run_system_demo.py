#!/usr/bin/env python3
"""Run the resume -> match -> learning-path loop without external services."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.platform.service import PlatformService


DEFAULT_RESUME = ROOT / "examples" / "system_demo" / "resume.txt"
DEFAULT_TARGET = ROOT / "examples" / "system_demo" / "target_role.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", type=Path, default=DEFAULT_RESUME)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    service = PlatformService()
    profile = service.parse_resume_text(args.resume.read_text(encoding="utf-8"))
    target = json.loads(args.target.read_text(encoding="utf-8"))
    result = {
        "schema_version": "1.0",
        "resume_profile": profile,
        **service.diagnose(resume_profile=profile, target_role=target),
        "graph_preview": service.graph_preview(target),
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(args.output)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
