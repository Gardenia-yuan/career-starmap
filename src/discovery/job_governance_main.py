#!/usr/bin/env python3
"""Build the review-gated new-job governance plan without executing paid tasks.

This entry makes the governance chain explicit.  It deliberately stops at a
plan: model calls require a separate, budgeted approval and the final output is
always a human-review candidate, never an automatic dictionary publication.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]


def validate_output_dir(output_dir: Path, input_paths: list[Path]) -> None:
    """Require an isolated empty directory before the governance CLI writes."""
    resolved_output = output_dir.resolve()
    if resolved_output == ROOT:
        raise ValueError("output directory must not be the repository root")
    for input_path in input_paths:
        resolved_input = input_path.resolve()
        if resolved_output == resolved_input or resolved_output in resolved_input.parents:
            raise ValueError("output directory must not be an ancestor of an input")
    if output_dir.exists():
        if not output_dir.is_dir():
            raise ValueError("output directory must be a dedicated directory")
        if any(output_dir.iterdir()):
            raise ValueError("output directory must be empty")


def step(
    order: int,
    name: str,
    entry: str,
    inputs: dict[str, str],
    outputs: dict[str, str],
    execution: str,
    condition: str = "always",
) -> dict[str, Any]:
    return {
        "order": order,
        "name": name,
        "entry": entry,
        "inputs": inputs,
        "outputs": outputs,
        "execution": execution,
        "condition": condition,
    }


def build_plan(
    structured_input: Path,
    discovery_dir: Path,
    output_dir: Path,
    position_dictionary: Path,
    flash_config: Path,
    pro_config: Path,
    target_year: int | None,
) -> dict[str, Any]:
    semantic_tasks = discovery_dir / "LLM语义判定任务.json"
    flash = output_dir / "flash_decisions.json"
    pro = output_dir / "pro_decisions.json"
    arbitration_tasks = output_dir / "arbitration_tasks.json"
    consensus = output_dir / "consensus_decisions.json"
    merged = output_dir / "merged_decisions.json"
    arbitration_results = output_dir / "arbitration_results.json"
    decided_discovery = output_dir / "discovery_with_decisions"
    definition_tasks = decided_discovery / "LLM岗位定义任务.json"
    definition_results = output_dir / "role_definition_results.json"
    validated = output_dir / "validated_role_definitions.json"
    collision_guarded = output_dir / "collision_guarded_role_definitions.json"
    consolidated = output_dir / "candidate_role_families.json"

    stages = [
        step(1, "flash_semantic_review", "src/discovery/run_guarded_llm_tasks.py",
             {"tasks": str(semantic_tasks), "config": str(flash_config)},
             {"decisions": str(flash)}, "explicit_api_budget_required"),
        step(2, "pro_semantic_review", "src/discovery/run_guarded_llm_tasks.py",
             {"tasks": str(semantic_tasks), "config": str(pro_config)},
             {"decisions": str(pro)}, "explicit_api_budget_required"),
        step(3, "dual_model_merge", "src/discovery/merge_dual_model_decisions.py",
             {"tasks": str(semantic_tasks), "flash": str(flash), "pro": str(pro)},
             {"arbitration_tasks": str(arbitration_tasks), "consensus_decisions": str(consensus)},
             "local_after_reviews"),
        step(4, "pro_arbitration", "src/discovery/run_guarded_llm_tasks.py",
             {"tasks": str(arbitration_tasks), "config": str(pro_config)},
             {"decisions": str(arbitration_results)}, "explicit_api_budget_required",
             "only_if_arbitration_tasks_nonempty"),
        step(5, "finalize_semantic_decisions", "src/discovery/merge_dual_model_decisions.py",
             {"tasks": str(semantic_tasks), "flash": str(flash), "pro": str(pro),
              "arbitration_results": str(arbitration_results)},
             {"decisions": str(merged)}, "local_required",
             "uses_arbitration_results_only_when_arbitration_is_required"),
        step(6, "regenerate_definition_tasks", "src/discovery/new_job_discovery.py",
             {"structured_jds": str(structured_input), "llm_decisions": str(merged)},
             {"discovery_dir": str(decided_discovery), "definition_tasks": str(definition_tasks)},
             "local_after_final_decisions"),
        step(7, "generate_role_definitions", "src/discovery/run_guarded_llm_tasks.py",
             {"tasks": str(definition_tasks), "config": str(pro_config)},
             {"definitions": str(definition_results)}, "explicit_api_budget_required",
             "only_for_potential_independent_role_candidates"),
        step(8, "validate_role_definitions", "src/discovery/validate_role_definitions.py",
             {"tasks": str(definition_tasks), "results": str(definition_results)},
             {"definitions": str(validated)}, "local_required"),
        step(9, "apply_name_collision_guardrail", "src/discovery/apply_definition_collision_guardrail.py",
             {"decisions": str(merged), "definitions": str(validated),
              "position_dictionary": str(position_dictionary)},
             {"definitions": str(collision_guarded),
              "report": str(output_dir / "definition_collision_report.json")},
             "local_required"),
        step(10, "consolidate_candidate_role_families", "src/discovery/consolidate_role_definitions.py",
             {"definitions": str(collision_guarded)},
             {"candidate_role_families": str(consolidated),
              "report": str(output_dir / "candidate_role_family_merge_report.json")},
             "local_required"),
        step(11, "human_review", "manual_review_gate",
             {"candidate_role_families": str(consolidated)},
             {"decision": "human_approval_record"}, "human_approval_required"),
    ]
    return {
        "workflow": "new_job_candidate_governance_v1",
        "status": "plan_only_not_executed",
        "target_year": target_year,
        "source_discovery_dir": str(discovery_dir),
        "safety": {
            "api_called": False,
            "automatic_dictionary_publication": False,
            "candidate_is_not_a_formal_new_job": True,
        },
        "stages": stages,
        "module_policy": {
            "src/discovery/llm_workflow.py": "internal_prompt_and_compatibility_component_only",
            "src/discovery/run_guarded_llm_tasks.py": "only_allowed_model_execution_entry",
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成新岗位治理执行计划（不调用API）")
    parser.add_argument("--structured-input", required=True)
    parser.add_argument("--discovery-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--position-dictionary", required=True)
    parser.add_argument("--flash-config", default="config/llm.deepseek.json")
    parser.add_argument("--pro-config", default="config/llm.deepseek.pro.json")
    parser.add_argument("--target-year", type=int)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    input_paths = [
        Path(args.structured_input),
        Path(args.discovery_dir),
        Path(args.position_dictionary),
        Path(args.flash_config),
        Path(args.pro_config),
    ]
    validate_output_dir(output_dir, input_paths)
    output_dir.mkdir(parents=True, exist_ok=True)
    plan = build_plan(
        Path(args.structured_input), Path(args.discovery_dir), output_dir,
        Path(args.position_dictionary), Path(args.flash_config), Path(args.pro_config),
        args.target_year,
    )
    plan_path = output_dir / "governance_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": plan["status"], "plan": str(plan_path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
