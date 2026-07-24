#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2022—2026 分批自举字典：抽取、AI提议、人工批准、版本化、最终冻结重跑。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

try:
    from ..common.dictionary_paths import dictionary_paths
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.dictionary_paths import dictionary_paths


ROOT = Path(__file__).resolve().parents[2]
PREPARE_SCRIPT = ROOT / "src" / "preprocessing" / "prepare_cross_year_data.py"
LLM_SCRIPT = ROOT / "src" / "preprocessing" / "deepseek_low_confidence_workflow.py"
DICTIONARY_SCRIPT = ROOT / "src" / "preprocessing" / "dictionary_update_workflow.py"

SEED_DICTIONARIES = dictionary_paths("seed")
REVIEWED_FILENAMES = {
    "position": "position_dict.reviewed.json",
    "skill": "skill_dict.reviewed.json",
    "responsibility": "responsibility_dict.reviewed.json",
    "scenario": "scenario_dict.reviewed.json",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dictionary_counts(paths: Dict[str, Path]) -> Dict[str, int]:
    result: Dict[str, int] = {}
    for kind, path in paths.items():
        data = json.loads(path.read_text(encoding="utf-8"))
        if kind == "skill":
            result[kind] = len(data.get("skills", {}))
        elif kind == "position":
            result[kind] = len(data.get("position_standard", {}))
        elif kind == "responsibility":
            result[kind] = len(data.get("responsibility_taxonomy", []))
        else:
            result[kind] = len(data.get("scenario_dictionary", []))
    return result


def iteration_dir(workspace: Path, iteration: int) -> Path:
    return workspace / f"iteration_{iteration:02d}"


def input_dictionaries(workspace: Path, iteration: int) -> Dict[str, Path]:
    if iteration == 1:
        return dict(SEED_DICTIONARIES)
    previous = iteration_dir(workspace, iteration - 1) / "reviewed_dictionaries"
    paths = {kind: previous / filename for kind, filename in REVIEWED_FILENAMES.items()}
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise SystemExit(
            "上一轮字典尚未完成人工批准，不能开始下一轮：\n" + "\n".join(missing)
        )
    return paths


def dictionary_args(paths: Dict[str, Path]) -> List[str]:
    return [
        "--position-dict", str(paths["position"]),
        "--skill-dict", str(paths["skill"]),
        "--responsibility-dict", str(paths["responsibility"]),
        "--scenario-dict", str(paths["scenario"]),
    ]


def run(command: List[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def prepare_iteration(args: argparse.Namespace, workspace: Path) -> None:
    current = iteration_dir(workspace, args.iteration)
    processed = current / "processed"
    llm_output = current / "llm_extraction"
    dictionary_output = current / "dictionary_update"
    dictionaries = input_dictionaries(workspace, args.iteration)
    offset = (args.iteration - 1) * args.batch_per_year

    prepare_command = [
        sys.executable, str(PREPARE_SCRIPT),
        "--output-dir", str(processed),
        "--years", *[str(year) for year in args.years],
        "--limit-per-year", str(args.batch_per_year),
        "--offset-per-year", str(offset),
        *dictionary_args(dictionaries),
    ]
    run(prepare_command)

    normalized = processed / "normalized_jds_2020_2026.jsonl"
    review_pool = processed / "low_confidence_records.jsonl"
    llm_command = [
        sys.executable, str(LLM_SCRIPT),
        "--input", str(review_pool),
        "--all-records", str(normalized),
        "--output-dir", str(llm_output),
        "--max-records", str(args.max_llm_records),
        "--min-priority", str(args.min_llm_priority),
        "--budget-yuan", str(args.budget_yuan),
        "--skill-dict", str(dictionaries["skill"]),
        "--position-dict", str(dictionaries["position"]),
    ]
    if args.execute_deepseek:
        llm_command.append("--execute")
    run(llm_command)

    dictionary_command = [
        sys.executable, str(DICTIONARY_SCRIPT),
        "--input", str(normalized),
        "--llm-overlays", str(llm_output / "validated_overlays.jsonl"),
        "--output-dir", str(dictionary_output),
        "--min-frequency", str(args.min_frequency),
        "--min-companies", str(args.min_companies),
        "--max-candidates", str(args.max_dictionary_candidates),
        "--budget-yuan", str(args.budget_yuan),
        *dictionary_args(dictionaries),
    ]
    if args.execute_deepseek:
        dictionary_command.append("--execute")
    run(dictionary_command)

    report = {
        "iteration": args.iteration,
        "years": args.years,
        "batch_per_year": args.batch_per_year,
        "offset_per_year": offset,
        "execute_deepseek": args.execute_deepseek,
        "input_dictionaries": {
            kind: {"path": str(path.resolve()), "sha256": sha256(path)}
            for kind, path in dictionaries.items()
        },
        "input_dictionary_counts": dictionary_counts(dictionaries),
        "human_review_file": str((dictionary_output / "dictionary_human_review.csv").resolve()),
        "next_step": (
            f"人工审核后运行：scripts\\run_dictionary_iteration.cmd --iteration {args.iteration} "
            "--apply-approved"
        ),
    }
    current.mkdir(parents=True, exist_ok=True)
    (current / "iteration_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


def apply_iteration(args: argparse.Namespace, workspace: Path) -> None:
    current = iteration_dir(workspace, args.iteration)
    dictionaries = input_dictionaries(workspace, args.iteration)
    review_path = Path(args.review_csv) if args.review_csv else (
        current / "dictionary_update" / "dictionary_human_review.csv"
    )
    if not review_path.exists():
        raise SystemExit(f"人工审核表不存在：{review_path}")
    reviewed_dir = current / "reviewed_dictionaries"
    run([
        sys.executable, str(DICTIONARY_SCRIPT),
        "--apply-approved", str(review_path),
        "--reviewed-output-dir", str(reviewed_dir),
        "--output-dir", str(current / "dictionary_update"),
        *dictionary_args(dictionaries),
    ])
    reviewed = {kind: reviewed_dir / filename for kind, filename in REVIEWED_FILENAMES.items()}
    report = {
        "iteration": args.iteration,
        "review_file": str(review_path.resolve()),
        "output_dictionaries": {
            kind: {"path": str(path.resolve()), "sha256": sha256(path)}
            for kind, path in reviewed.items()
        },
        "output_dictionary_counts": dictionary_counts(reviewed),
        "next_step": f"开始第 {args.iteration + 1} 轮，或使用 --finalize 冻结并重跑全部数据",
    }
    (current / "approval_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


def finalize(args: argparse.Namespace, workspace: Path) -> None:
    current = iteration_dir(workspace, args.iteration)
    reviewed_dir = current / "reviewed_dictionaries"
    dictionaries = {kind: reviewed_dir / filename for kind, filename in REVIEWED_FILENAMES.items()}
    missing = [str(path) for path in dictionaries.values() if not path.exists()]
    if missing:
        raise SystemExit("本轮尚未批准并生成字典：\n" + "\n".join(missing))
    final_output = Path(args.final_output_dir)
    run([
        sys.executable, str(PREPARE_SCRIPT),
        "--output-dir", str(final_output),
        "--years", *[str(year) for year in args.years],
        *dictionary_args(dictionaries),
    ])
    report = {
        "frozen_from_iteration": args.iteration,
        "years": args.years,
        "final_output_dir": str(final_output.resolve()),
        "dictionary_counts": dictionary_counts(dictionaries),
        "dictionary_hashes": {kind: sha256(path) for kind, path in dictionaries.items()},
        "important": "最终数据已使用同一冻结字典从头重跑，允许进行跨年度比较。",
    }
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "final_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="2022—2026分批自举式字典更新")
    parser.add_argument("--iteration", type=int, required=True)
    parser.add_argument("--years", nargs="+", type=int, default=[2022, 2023, 2024, 2025, 2026])
    parser.add_argument("--workspace", default=str(ROOT / "outputs" / "dictionary_bootstrap_2022_2026"))
    parser.add_argument("--batch-per-year", type=int, default=2000)
    parser.add_argument("--max-llm-records", type=int, default=500)
    parser.add_argument("--min-llm-priority", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--max-dictionary-candidates", type=int, default=300)
    parser.add_argument("--min-frequency", type=int, default=5)
    parser.add_argument("--min-companies", type=int, default=2)
    parser.add_argument("--budget-yuan", type=float, default=5.0)
    parser.add_argument("--execute-deepseek", action="store_true")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply-approved", action="store_true")
    actions.add_argument("--finalize", action="store_true")
    parser.add_argument("--review-csv")
    parser.add_argument(
        "--final-output-dir",
        default=str(ROOT / "data" / "processed" / "cross_year_2022_2026_final"),
    )
    args = parser.parse_args()
    if args.iteration < 1 or args.batch_per_year < 1:
        parser.error("iteration 和 batch-per-year 必须大于0")
    return args


def main() -> None:
    args = parse_args()
    workspace = Path(args.workspace)
    if args.apply_approved:
        apply_iteration(args, workspace)
    elif args.finalize:
        finalize(args, workspace)
    else:
        prepare_iteration(args, workspace)


if __name__ == "__main__":
    main()
