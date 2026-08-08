#!/usr/bin/env python3
"""Unified, review-gated entry for dictionary candidate construction."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "dictionary_build_candidate_v1.json"


def load_config(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("safety", {}).get("registry_alias_update_allowed") is not False:
        raise ValueError("统一字典入口必须禁止自动修改 registry 别名")
    if data.get("safety", {}).get("automatic_publication_allowed") is not False:
        raise ValueError("统一字典入口必须禁止自动发布")
    return data


def build_plan(config: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    return {
        "workflow_version": config["workflow_version"],
        "status": "plan_only_not_executed",
        "base_dictionaries": config["base_dictionaries"],
        "default_candidate_types": config["default_candidate_types"],
        "deferred_candidate_types": config["deferred_candidate_types"],
        "actions": [
            {"order": 1, "action": "mine", "api": False, "output": "candidate inventory and review tasks"},
            {"order": 2, "action": "review", "api": True, "gate": "explicit flag and budget"},
            {"order": 3, "action": "compare-reviews", "api": False, "gate": "two independent review files"},
            {"order": 4, "action": "prepare-consensus", "api": False, "gate": "dual-model consensus"},
            {"order": 5, "action": "apply-reviewed", "api": False, "gate": "human approval required"},
            {"order": 6, "action": "register-candidate", "api": False,
             "gate": "future explicit step; never changes production/formal alias"},
        ],
        "module_destinations": config["module_destinations"],
        "safety": {
            **config["safety"],
            "api_called": False,
            "files_processed": 0,
            "registry_changed": False,
        },
        "plan_output_dir": str(output_dir),
    }


def ensure_small_run(max_records: int, allow_large_run: bool) -> None:
    if (max_records == 0 or max_records > 10) and not allow_large_run:
        raise ValueError("超过10条或不限量运行必须显式提供 --allow-large-run")


def resolve_base_paths(config: dict[str, Any]) -> dict[str, Path]:
    paths = {kind: (ROOT / value).resolve() for kind, value in config["base_dictionaries"].items()}
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("基础字典不完整：\n" + "\n".join(missing))
    return paths


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def assert_review_types_allowed(review_path: Path, allowed_types: set[str]) -> None:
    with review_path.open("r", encoding="utf-8-sig", newline="") as handle:
        found = {
            str(row.get("candidate_type") or "").strip()
            for row in csv.DictReader(handle)
            if str(row.get("human_decision") or "").strip().lower()
            in {"approve", "批准", "通过", "yes"}
        }
    forbidden = sorted(found - allowed_types)
    if forbidden:
        raise ValueError(f"审核表含当前阶段禁止发布的候选类型：{forbidden}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="统一字典构筑入口（默认只生成计划）")
    parser.add_argument("--action", choices=(
        "plan", "mine", "review", "compare-reviews", "prepare-consensus", "apply-reviewed",
    ), default="plan")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--input")
    parser.add_argument("--output-dir", default=str(ROOT / "outputs" / "dictionary_build_candidate_v1"))
    parser.add_argument("--candidate-types", nargs="+", choices=("skill", "position", "responsibility", "scenario"))
    parser.add_argument("--max-records", type=int, default=3)
    parser.add_argument("--max-candidates", type=int, default=30)
    parser.add_argument("--allow-large-run", action="store_true")
    parser.add_argument("--execute-api", action="store_true")
    parser.add_argument("--budget-cny", type=float, default=1.0)
    parser.add_argument("--flash-review")
    parser.add_argument("--pro-review")
    parser.add_argument("--consensus")
    parser.add_argument("--review-file")
    parser.add_argument("--candidate-version-dir")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config(Path(args.config))
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plan = build_plan(config, output_dir)
    plan_path = output_dir / "dictionary_build_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.action == "plan":
        print(json.dumps({"status": plan["status"], "plan": str(plan_path)}, ensure_ascii=False))
        return

    base = resolve_base_paths(config)
    candidate_types = args.candidate_types or config["default_candidate_types"]
    if any(value in set(config["deferred_candidate_types"]) for value in candidate_types):
        raise ValueError("职责和场景字典仍为最后待办，当前统一入口不允许构筑这两类候选")

    if args.action in {"mine", "review"}:
        if not args.input:
            raise ValueError("mine/review 必须提供 --input")
        ensure_small_run(args.max_records, args.allow_large_run)
        if args.action == "review" and not args.execute_api:
            raise ValueError("review 调用模型必须显式提供 --execute-api")
        command = [
            sys.executable, str(ROOT / config["core_engine"]),
            "--input", args.input, "--output-dir", str(output_dir / "core"),
            "--max-records", str(args.max_records), "--max-candidates", str(args.max_candidates),
            "--budget-yuan", str(args.budget_cny), "--candidate-types", *candidate_types,
            "--position-dict", str(base["position"]), "--skill-dict", str(base["skill"]),
            "--responsibility-dict", str(base["responsibility"]), "--scenario-dict", str(base["scenario"]),
        ]
        if args.action == "review":
            command.append("--execute")
        run(command)
    elif args.action == "compare-reviews":
        if not args.flash_review or not args.pro_review:
            raise ValueError("compare-reviews 必须提供 --flash-review 和 --pro-review")
        run([sys.executable, str(ROOT / "tools/dictionary_maintenance/compare_dictionary_reviews.py"),
             "--flash", args.flash_review, "--pro", args.pro_review,
             "--output-dir", str(output_dir / "dual_model")])
    elif args.action == "prepare-consensus":
        if not args.consensus:
            raise ValueError("prepare-consensus 必须提供 --consensus")
        run([sys.executable, str(ROOT / "tools/dictionary_maintenance/prepare_consensus_publication.py"),
             "--consensus", args.consensus,
             "--output", str(output_dir / "consensus_human_review.csv")])
    elif args.action == "apply-reviewed":
        if not args.review_file or not args.candidate_version_dir:
            raise ValueError("apply-reviewed 必须提供 --review-file 和 --candidate-version-dir")
        candidate_dir = Path(args.candidate_version_dir).resolve()
        version_root = (ROOT / "data/dictionaries/versions").resolve()
        if version_root not in candidate_dir.parents:
            raise ValueError("候选字典只能写入 data/dictionaries/versions 下的新版本目录")
        if candidate_dir.exists():
            raise FileExistsError("候选版本目录已存在，拒绝覆盖")
        assert_review_types_allowed(Path(args.review_file), set(config["default_candidate_types"]))
        run([
            sys.executable, str(ROOT / config["core_engine"]),
            "--output-dir", str(output_dir / "apply"), "--apply-approved", args.review_file,
            "--reviewed-output-dir", str(candidate_dir),
            "--require-human-approval",
            "--position-dict", str(base["position"]), "--skill-dict", str(base["skill"]),
            "--responsibility-dict", str(base["responsibility"]), "--scenario-dict", str(base["scenario"]),
        ])

    print(json.dumps({
        "status": "action_completed_without_registry_alias_change",
        "action": args.action,
        "plan": str(plan_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
