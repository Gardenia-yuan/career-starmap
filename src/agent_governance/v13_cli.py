"""Unified v1.3 command-line entry for governed runs and acceptance artifacts."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
from typing import Any, Mapping, Sequence


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOVERNANCE_CONFIG = ROOT / "config" / "agent_governance_v1.json"
DEFAULT_FLASH_CONFIG = ROOT / "config" / "llm.deepseek.json"
DEFAULT_PRO_CONFIG = ROOT / "config" / "llm.deepseek.pro.json"


def _unavailable(
    command: str,
    inputs: Mapping[str, Path | None],
) -> dict[str, Any] | None:
    missing = [
        {"name": name, "path": str(path) if path is not None else None}
        for name, path in inputs.items()
        if path is None or not path.is_file()
    ]
    if not missing:
        return None
    return {
        "status": "UNAVAILABLE",
        "command": command,
        "executed": False,
        "missing_inputs": missing,
        "formal_publication_allowed": False,
    }


def _reviewed_repository(reviewed_cases_path: Path):
    from .evolution.schemas import ReviewedCase
    from .tools.reviewed_case_tools import ReviewedCaseRepository

    raw = json.loads(reviewed_cases_path.read_text(encoding="utf-8"))
    cases = [ReviewedCase.model_validate_json(json.dumps(row)) for row in raw]
    return ReviewedCaseRepository.from_cases(cases), cases


def _input_status(path: Path | None, *, review_rows: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "path": str(path) if path is not None else None,
        "available": path is not None and path.is_file(),
        "count": 0,
    }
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
    review_rows_path: Path | None = None,
    reviewed_cases_path: Path | None = None,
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


def command_shadow(
    variant: str,
    output_dir: Path,
    budget: float,
    *,
    task_file: Path | None = None,
    candidate_file: Path | None = None,
    upstream_manifest: Path | None = None,
    review_rows_path: Path | None = None,
    governance_config: Path = DEFAULT_GOVERNANCE_CONFIG,
    flash_config: Path = DEFAULT_FLASH_CONFIG,
    pro_config: Path = DEFAULT_PRO_CONFIG,
    position_dictionary: Path | None = None,
    reviewed_cases_path: Path | None = None,
) -> dict[str, Any]:
    required: dict[str, Path | None] = {
        "task_file": task_file,
        "candidate_file": candidate_file,
        "upstream_manifest": upstream_manifest,
        "review_rows": review_rows_path,
        "governance_config": governance_config,
    }
    if variant in {"A", "B"}:
        required["pro_config"] = pro_config
    else:
        required.update(flash_config=flash_config, pro_config=pro_config)
    if variant in {"C2", "D"}:
        required["position_dictionary"] = position_dictionary
    if variant == "D":
        required["reviewed_cases"] = reviewed_cases_path
    unavailable = _unavailable("shadow", required)
    if unavailable is not None:
        return unavailable

    from .acceptance import load_review_rows

    ids = [str(row["candidate_id"]) for row in load_review_rows(review_rows_path)]
    if variant in {"A", "B"}:
        from .ablation_shadow import run_actual_ab_variant

        return run_actual_ab_variant(
            variant=variant,
            task_file=task_file,
            candidate_file=candidate_file,
            upstream_manifest=upstream_manifest,
            governance_config=governance_config,
            model_config=pro_config,
            output_dir=output_dir,
            subject_ids=ids,
            hard_budget_cny=budget,
        )
    paths = {
        "task_file": task_file,
        "candidate_file": candidate_file,
        "upstream_manifest": upstream_manifest,
        "governance_config": governance_config,
        "flash_config": flash_config,
        "pro_config": pro_config,
    }
    if variant in {"C1_INITIAL", "C1_FIXED_EXTENDED"}:
        from .shadow import run_real_shadow

        return run_real_shadow(
            **paths,
            output_dir=output_dir,
            hard_budget_cny=budget,
            max_candidates=len(ids),
            subject_ids=ids,
            max_evidence_records=3 if variant == "C1_INITIAL" else None,
        )

    from .c2_shadow import run_real_c2_shadow

    repository = None
    cases = []
    if reviewed_cases_path is not None:
        repository, cases = _reviewed_repository(reviewed_cases_path)
    genome = None
    if variant == "D":
        from .evolution.challenger import build_challenger
        from .evolution.diagnosis import diagnose_error_patterns
        from .evolution.genome import default_genome

        diagnoses = diagnose_error_patterns(cases)
        if not diagnoses:
            raise RuntimeError("NO_DIAGNOSIS_AVAILABLE_FOR_D")
        genome = build_challenger(default_genome(), diagnoses[0]).genome
    return run_real_c2_shadow(
        **paths,
        position_dictionary=position_dictionary,
        output_dir=output_dir,
        reviewed_case_repository=repository,
        hard_budget_cny=budget,
        max_candidates=len(ids),
        subject_ids=ids,
        genome=genome,
    )


def command_ability(
    output_dir: Path,
    budget: float,
    max_candidates: int,
    *,
    changes_file: Path | None = None,
    evidence_file: Path | None = None,
    upstream_manifest: Path | None = None,
    governance_config: Path = DEFAULT_GOVERNANCE_CONFIG,
    flash_config: Path = DEFAULT_FLASH_CONFIG,
) -> dict[str, Any]:
    required = {
        "changes_file": changes_file,
        "evidence_file": evidence_file,
        "upstream_manifest": upstream_manifest,
        "governance_config": governance_config,
        "flash_config": flash_config,
    }
    unavailable = _unavailable("ability-shadow", required)
    if unavailable is not None:
        return unavailable

    from .ability_shadow import run_real_ability_shadow

    return run_real_ability_shadow(
        changes_file=changes_file,
        evidence_file=evidence_file,
        upstream_manifest=upstream_manifest,
        governance_config=governance_config,
        flash_config=flash_config,
        output_dir=output_dir,
        max_candidates=max_candidates,
        hard_budget_cny=budget,
    )


def command_ability_replay(
    output_dir: Path,
    max_candidates: int,
    *,
    changes_file: Path | None = None,
    evidence_file: Path | None = None,
    upstream_manifest: Path | None = None,
    governance_config: Path = DEFAULT_GOVERNANCE_CONFIG,
) -> dict[str, Any]:
    required = {
        "changes_file": changes_file,
        "evidence_file": evidence_file,
        "upstream_manifest": upstream_manifest,
        "governance_config": governance_config,
    }
    unavailable = _unavailable("ability-replay", required)
    if unavailable is not None:
        return unavailable

    from .ability_shadow import run_ability_offline_replay

    return run_ability_offline_replay(
        changes_file=changes_file,
        evidence_file=evidence_file,
        upstream_manifest=upstream_manifest,
        governance_config=governance_config,
        output_dir=output_dir,
        max_candidates=max_candidates,
    )


def command_acceptance_report(
    review_rows_path: Path | None,
    cells: Mapping[str, Sequence[Path]],
    output_path: Path,
) -> dict[str, Any]:
    required: dict[str, Path | None] = {"review_rows": review_rows_path}
    for name, paths in cells.items():
        for index, path in enumerate(paths):
            required[f"cell:{name}:{index}"] = path
    unavailable = _unavailable("acceptance-report", required)
    if unavailable is not None:
        return unavailable

    from .acceptance import write_actual_ablation_report

    return write_actual_ablation_report(review_rows_path, cells, output_path)


def command_demo(report_path: Path | None) -> dict[str, Any]:
    unavailable = _unavailable("demo", {"report": report_path})
    if unavailable is not None:
        return unavailable
    value = json.loads(report_path.read_text(encoding="utf-8"))
    return {
        "protocol_id": value["protocol_id"],
        "case_count": value["case_count"],
        "metrics": {
            name: {
                key: row[key]
                for key in (
                    "accuracy",
                    "defer_rate",
                    "evidence_violation_rate",
                    "actual_cost_cny",
                )
            }
            for name, row in value["cells"].items()
        },
        "promotion": value["c2_d"],
    }


def _add_shadow_inputs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--task-file", type=Path)
    parser.add_argument("--candidate-file", type=Path)
    parser.add_argument("--upstream-manifest", type=Path)
    parser.add_argument("--review-rows", type=Path)
    parser.add_argument("--governance-config", type=Path, default=DEFAULT_GOVERNANCE_CONFIG)
    parser.add_argument("--flash-config", type=Path, default=DEFAULT_FLASH_CONFIG)
    parser.add_argument("--pro-config", type=Path, default=DEFAULT_PRO_CONFIG)
    parser.add_argument("--position-dictionary", type=Path)
    parser.add_argument("--reviewed-cases", type=Path)


def _add_ability_inputs(parser: argparse.ArgumentParser, *, include_flash: bool) -> None:
    parser.add_argument("--changes-file", type=Path)
    parser.add_argument("--evidence-file", type=Path)
    parser.add_argument("--upstream-manifest", type=Path)
    parser.add_argument("--governance-config", type=Path, default=DEFAULT_GOVERNANCE_CONFIG)
    if include_flash:
        parser.add_argument("--flash-config", type=Path, default=DEFAULT_FLASH_CONFIG)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="v1.3多智能体岗位治理统一入口")
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status")
    status.add_argument("--review-rows", type=Path)
    status.add_argument("--reviewed-cases", type=Path)
    shadow = sub.add_parser("shadow")
    shadow.add_argument(
        "--variant",
        choices=["A", "B", "C1_INITIAL", "C1_FIXED_EXTENDED", "C2", "D"],
        required=True,
    )
    shadow.add_argument("--output-dir", type=Path, required=True)
    shadow.add_argument("--budget-cny", type=float, required=True)
    _add_shadow_inputs(shadow)
    ability = sub.add_parser("ability-shadow")
    ability.add_argument("--output-dir", type=Path, required=True)
    ability.add_argument("--budget-cny", type=float, required=True)
    ability.add_argument("--max-candidates", type=int, default=20)
    _add_ability_inputs(ability, include_flash=True)
    ability_replay = sub.add_parser("ability-replay")
    ability_replay.add_argument("--output-dir", type=Path, required=True)
    ability_replay.add_argument("--max-candidates", type=int, default=20)
    _add_ability_inputs(ability_replay, include_flash=False)
    report = sub.add_parser("acceptance-report")
    report.add_argument("--review-rows", type=Path)
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--cell", action="append", required=True, help="NAME=manifest[,manifest]")
    demo = sub.add_parser("demo")
    demo.add_argument("--report", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "status":
        value = command_status(args.review_rows, args.reviewed_cases)
    elif args.command == "shadow":
        value = command_shadow(
            args.variant,
            args.output_dir,
            args.budget_cny,
            task_file=args.task_file,
            candidate_file=args.candidate_file,
            upstream_manifest=args.upstream_manifest,
            review_rows_path=args.review_rows,
            governance_config=args.governance_config,
            flash_config=args.flash_config,
            pro_config=args.pro_config,
            position_dictionary=args.position_dictionary,
            reviewed_cases_path=args.reviewed_cases,
        )
    elif args.command == "ability-shadow":
        value = command_ability(
            args.output_dir,
            args.budget_cny,
            args.max_candidates,
            changes_file=args.changes_file,
            evidence_file=args.evidence_file,
            upstream_manifest=args.upstream_manifest,
            governance_config=args.governance_config,
            flash_config=args.flash_config,
        )
    elif args.command == "ability-replay":
        value = command_ability_replay(
            args.output_dir,
            args.max_candidates,
            changes_file=args.changes_file,
            evidence_file=args.evidence_file,
            upstream_manifest=args.upstream_manifest,
            governance_config=args.governance_config,
        )
    elif args.command == "acceptance-report":
        cells = {}
        for item in args.cell:
            name, raw_paths = item.split("=", 1)
            cells[name] = [Path(value) for value in raw_paths.split(",")]
        value = command_acceptance_report(args.review_rows, cells, args.output)
    else:
        value = command_demo(args.report)
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
