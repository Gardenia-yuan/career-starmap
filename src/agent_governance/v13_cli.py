"""Unified v1.3 command-line entry for governed runs and acceptance artifacts."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FULL_RUN = ROOT / "outputs" / "historical_pre_p8" / "full_run_zero_llm_20220807"
JOB_DIR = FULL_RUN / "new_job_discovery_v2_guarded"
ABILITY_DIR = FULL_RUN / "job_ability_evolution"
ACCEPTANCE = ROOT / "outputs" / "agent_governance_v1_3_acceptance"
REVIEW_ROWS = ACCEPTANCE / "human_review_50" / "simulated_review_rows.json"
REVIEWED_CASES = ACCEPTANCE / "replay_20260809" / "reviewed_cases.json"


def _pick_json(directory: Path, required: set[str]) -> Path:
    for path in directory.glob("*.json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if isinstance(value, list) and value and required.issubset(value[0]):
            return path
    raise FileNotFoundError(f"No JSON input with keys {sorted(required)} under {directory}")


def _reviewed_repository():
    from .evolution.schemas import ReviewedCase
    from .tools.reviewed_case_tools import ReviewedCaseRepository

    raw = json.loads(REVIEWED_CASES.read_text(encoding="utf-8"))
    cases = [ReviewedCase.model_validate_json(json.dumps(row)) for row in raw]
    return ReviewedCaseRepository.from_cases(cases), cases


def _common_paths() -> dict[str, Path]:
    return {
        "task_file": _pick_json(JOB_DIR, {"task_type", "candidate", "evidence"}),
        "candidate_file": _pick_json(JOB_DIR, {"candidate_id", "tentative_name", "required_skills", "classification"}),
        "upstream_manifest": FULL_RUN / "run_manifest.json",
        "governance_config": ROOT / "config" / "agent_governance_v1.json",
        "flash_config": ROOT / "config" / "llm.deepseek.json",
        "pro_config": ROOT / "config" / "llm.deepseek.pro.json",
    }


def _input_status(path: Path, *, review_rows: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"path": str(path), "available": path.is_file(), "count": 0}
    if not result["available"]:
        return result
    try:
        if review_rows:
            from .acceptance import load_review_rows

            result["count"] = len(load_review_rows(path))
        else:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, list):
                raise ValueError("INPUT_MUST_BE_A_JSON_LIST")
            result["count"] = len(value)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result.update(available=False, error=f"{type(exc).__name__}: {exc}")
    return result


def command_status(
    review_rows_path: Path = REVIEW_ROWS,
    reviewed_cases_path: Path = REVIEWED_CASES,
) -> dict[str, Any]:
    packages = {}
    for name in ("pydantic", "langgraph", "langgraph-checkpoint-sqlite"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    review_rows = _input_status(review_rows_path, review_rows=True)
    reviewed_cases = _input_status(reviewed_cases_path)
    return {
        "python_governance_entry": "python -m src.agent_governance",
        "packages": packages,
        "review_row_count": review_rows["count"],
        "reviewed_memory_case_count": reviewed_cases["count"],
        "inputs": {
            "review_rows": review_rows,
            "reviewed_cases": reviewed_cases,
        },
        "formal_publication_allowed": False,
    }


def command_shadow(variant: str, output_dir: Path, budget: float) -> dict[str, Any]:
    from .ablation_shadow import run_actual_ab_variant
    from .acceptance import load_review_rows
    from .c2_shadow import run_real_c2_shadow
    from .evolution.challenger import build_challenger
    from .evolution.diagnosis import diagnose_error_patterns
    from .evolution.genome import default_genome
    from .shadow import run_real_shadow

    paths = _common_paths()
    ids = [str(row["candidate_id"]) for row in load_review_rows(REVIEW_ROWS)]
    if variant in {"A", "B"}:
        return run_actual_ab_variant(
            variant=variant,
            task_file=paths["task_file"],
            candidate_file=paths["candidate_file"],
            upstream_manifest=paths["upstream_manifest"],
            governance_config=paths["governance_config"],
            model_config=paths["pro_config"],
            output_dir=output_dir,
            subject_ids=ids,
            hard_budget_cny=budget,
        )
    if variant in {"C1_INITIAL", "C1_FIXED_EXTENDED"}:
        return run_real_shadow(
            **paths,
            output_dir=output_dir,
            hard_budget_cny=budget,
            max_candidates=len(ids),
            subject_ids=ids,
            max_evidence_records=3 if variant == "C1_INITIAL" else None,
        )
    repository, cases = _reviewed_repository()
    genome = None
    if variant == "D":
        diagnoses = diagnose_error_patterns(cases)
        if not diagnoses:
            raise RuntimeError("NO_DIAGNOSIS_AVAILABLE_FOR_D")
        genome = build_challenger(default_genome(), diagnoses[0]).genome
    return run_real_c2_shadow(
        **paths,
        position_dictionary=ROOT / "data" / "dictionaries" / "versions" / "main_pipeline_candidate_v1" / "position" / "position_dictionary_v1_3.json",
        output_dir=output_dir,
        reviewed_case_repository=repository,
        hard_budget_cny=budget,
        max_candidates=len(ids),
        subject_ids=ids,
        genome=genome,
    )


def command_ability(output_dir: Path, budget: float, max_candidates: int) -> dict[str, Any]:
    from .ability_shadow import run_real_ability_shadow

    return run_real_ability_shadow(
        changes_file=_pick_json(ABILITY_DIR, {"change_id", "change_type", "baseline_years", "target_year"}),
        evidence_file=_pick_json(ABILITY_DIR, {"evidence_id", "change_id", "evidence_text", "jd_id"}),
        upstream_manifest=FULL_RUN / "run_manifest.json",
        governance_config=ROOT / "config" / "agent_governance_v1.json",
        flash_config=ROOT / "config" / "llm.deepseek.json",
        output_dir=output_dir,
        max_candidates=max_candidates,
        hard_budget_cny=budget,
    )


def command_ability_replay(output_dir: Path, max_candidates: int) -> dict[str, Any]:
    from .ability_shadow import run_ability_offline_replay

    return run_ability_offline_replay(
        changes_file=_pick_json(ABILITY_DIR, {"change_id", "change_type", "baseline_years", "target_year"}),
        evidence_file=_pick_json(ABILITY_DIR, {"evidence_id", "change_id", "evidence_text", "jd_id"}),
        upstream_manifest=FULL_RUN / "run_manifest.json",
        governance_config=ROOT / "config" / "agent_governance_v1.json",
        output_dir=output_dir,
        max_candidates=max_candidates,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="v1.3多智能体岗位治理统一入口")
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status")
    status.add_argument("--review-rows", type=Path, default=REVIEW_ROWS)
    status.add_argument("--reviewed-cases", type=Path, default=REVIEWED_CASES)
    shadow = sub.add_parser("shadow")
    shadow.add_argument("--variant", choices=["A", "B", "C1_INITIAL", "C1_FIXED_EXTENDED", "C2", "D"], required=True)
    shadow.add_argument("--output-dir", type=Path, required=True)
    shadow.add_argument("--budget-cny", type=float, required=True)
    ability = sub.add_parser("ability-shadow")
    ability.add_argument("--output-dir", type=Path, required=True)
    ability.add_argument("--budget-cny", type=float, required=True)
    ability.add_argument("--max-candidates", type=int, default=20)
    ability_replay = sub.add_parser("ability-replay")
    ability_replay.add_argument("--output-dir", type=Path, required=True)
    ability_replay.add_argument("--max-candidates", type=int, default=20)
    report = sub.add_parser("acceptance-report")
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--cell", action="append", required=True, help="NAME=manifest[,manifest]")
    demo = sub.add_parser("demo")
    demo.add_argument("--report", type=Path, default=ACCEPTANCE / "actual_50_20260809" / "v1_3_actual_ablation_report.json")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "status":
        value = command_status(args.review_rows, args.reviewed_cases)
    elif args.command == "shadow":
        value = command_shadow(args.variant, args.output_dir, args.budget_cny)
    elif args.command == "ability-shadow":
        value = command_ability(args.output_dir, args.budget_cny, args.max_candidates)
    elif args.command == "ability-replay":
        value = command_ability_replay(args.output_dir, args.max_candidates)
    elif args.command == "acceptance-report":
        from .acceptance import write_actual_ablation_report

        cells = {}
        for item in args.cell:
            name, raw_paths = item.split("=", 1)
            cells[name] = [Path(value) for value in raw_paths.split(",")]
        value = write_actual_ablation_report(REVIEW_ROWS, cells, args.output)
    else:
        value = json.loads(args.report.read_text(encoding="utf-8"))
        value = {
            "protocol_id": value["protocol_id"],
            "case_count": value["case_count"],
            "metrics": {
                name: {
                    key: row[key]
                    for key in ("accuracy", "defer_rate", "evidence_violation_rate", "actual_cost_cny")
                }
                for name, row in value["cells"].items()
            },
            "promotion": value["c2_d"],
        }
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
