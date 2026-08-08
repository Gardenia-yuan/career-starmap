#!/usr/bin/env python3
"""Build or verify the immutable engineering-main V1 freeze record."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
TARGET = (
    ROOT / "data" / "dictionaries" / "versions" / "main_pipeline_candidate_v1"
    / "engineering_freeze_v1.json"
)
METRICS = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "main_pipeline_recovery_v20260803" / "post_position_realtime_regression"
    / "evaluation" / "metrics_no_api.json"
)
RUNTIME_FILES = [
    "scripts/freeze_engineering_main_v1.py",
    "src/common/dictionary_paths.py",
    "src/acquisition/career_source_adapter.py",
    "src/pipeline/jd_structured_main.py",
    "src/pipeline/run_restored_skill_v33.py",
    "tools/dictionary_maintenance/dictionary_build_main.py",
    "src/discovery/new_job_discovery.py",
    "src/discovery/job_governance_main.py",
    "src/discovery/run_guarded_llm_tasks.py",
    "src/discovery/merge_dual_model_decisions.py",
    "src/discovery/validate_role_definitions.py",
    "src/discovery/apply_definition_collision_guardrail.py",
    "src/discovery/consolidate_role_definitions.py",
    "src/analytics/skill_trend_metrics.py",
    "src/analytics/job_heat_metrics.py",
    "src/analytics/job_ability_evolution.py",
]
CONFIG_FILES = [
    "config/main_pipeline_candidate_v1.json",
    "config/dictionary_build_candidate_v1.json",
    "config/career_source_integration_v1.json",
    "config/llm.deepseek.json",
    "config/llm.deepseek.pro.json",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def hash_files(paths: list[str]) -> dict[str, str]:
    missing = [value for value in paths if not (ROOT / value).exists()]
    if missing:
        raise FileNotFoundError("冻结运行文件缺失：\n" + "\n".join(missing))
    return {value: sha256(ROOT / value) for value in paths}


def dictionary_hashes(registry: dict[str, Any]) -> tuple[dict[str, str], bool]:
    entry = registry["versions"]["main_pipeline_candidate_v1"]
    actual: dict[str, str] = {}
    valid = True
    for kind, descriptor in entry["files"].items():
        value = sha256(ROOT / descriptor["path"])
        actual[kind] = value
        valid = valid and value == descriptor["sha256"]
    return actual, valid


def build_manifest(unit_tests_passed: int) -> dict[str, Any]:
    config = load_json(ROOT / "config" / "main_pipeline_candidate_v1.json")
    registry = load_json(ROOT / "data" / "dictionaries" / "registry.json")
    metrics = load_json(METRICS)
    dictionary_actual, dictionary_valid = dictionary_hashes(registry)
    aliases = registry["aliases"]
    stages = config.get("workflow", {}).get("stages", [])
    stage_entries = {
        row.get("stage"): row.get("entry") or row.get("service")
        for row in stages if isinstance(row, dict)
    }
    expected_stages = {
        "career_data_acquisition", "dictionary_build", "jd_structured_extraction",
        "skill_trends", "job_heat", "new_job_discovery", "new_job_governance",
        "job_ability_evolution",
    }
    architecture_complete = expected_stages.issubset(stage_entries)
    safety = config.get("safety", {})
    safety_valid = bool(
        safety.get("default_max_records") == 3
        and safety.get("large_run_requires_explicit_flag") is True
        and safety.get("api_execution_requires_explicit_flag") is True
        and safety.get("gold_files_forbidden_as_input") is True
    )
    engineering_gates = {
        "architecture_entries_complete": architecture_complete,
        "runtime_files_present": True,
        "dictionary_registry_hashes_match": dictionary_valid,
        "safe_defaults_enabled": safety_valid,
        "unit_tests_passed": unit_tests_passed >= 100,
        "regression_metrics_traceable": METRICS.exists(),
        "production_alias_unchanged": aliases.get("production") == "v3_frozen",
        "formal_alias_unchanged": aliases.get("formal") == "v3_frozen",
        "engineering_alias_points_to_bundle": aliases.get("engineering_main") == "main_pipeline_candidate_v1",
    }
    competition_gates = {
        "position_unseen_accuracy_at_least_90": False,
        "skill_end_to_end_f1_at_least_90": float(
            metrics["skill_canonical_end_to_end"]["f1"]
        ) >= 0.90,
        "scenario_f1_at_least_90": float(metrics["scenario_standard_id"]["f1"]) >= 0.90,
        "responsibility_precision_recall_f1_available_and_at_least_90": False,
        "resume_extraction_accuracy_at_least_90": False,
        "job_matching_accuracy_at_least_90": False,
        "unknown_blind_evaluation_completed": False,
    }
    engineering_approved = all(engineering_gates.values())
    competition_approved = all(competition_gates.values())
    return {
        "freeze_id": "engineering_main_v1_20260803",
        "pipeline_version": config["pipeline_version"],
        "status": "engineering_main_frozen_v1_not_production" if engineering_approved else "not_ready",
        "frozen_at": "2026-08-03",
        "scope": "engineering entry points, configs, dictionary assets and regression lineage",
        "aliases_at_freeze": aliases,
        "decisions": {
            "engineering_main_approved": engineering_approved,
            "competition_acceptance_approved": competition_approved,
            "production_alias_switch_approved": False,
            "historical_archive_may_proceed": engineering_approved,
        },
        "engineering_gates": engineering_gates,
        "competition_gates": competition_gates,
        "known_metrics": {
            "dataset": metrics["dataset"],
            "partition": metrics["dataset_partition"],
            "row_count": metrics["row_count"],
            "position_primary_exact_accuracy": metrics["position"]["primary_exact_accuracy"],
            "position_primary_or_secondary_accuracy": metrics["position"]["primary_or_reviewed_secondary_accuracy"],
            "skill_exact_entity_f1": metrics["skill_exact_entity_surface"]["f1"],
            "skill_enhanced_standard_id_f1": metrics["skill_standard_id_enhanced_symmetric"]["f1"],
            "skill_canonical_end_to_end_f1": metrics["skill_canonical_end_to_end"]["f1"],
            "scenario_standard_id_f1": metrics["scenario_standard_id"]["f1"],
            "responsibility_recall_only": metrics["responsibility_gold_mapping_recall_only"]["recall"],
        },
        "metric_lineage": {
            "path": str(METRICS.relative_to(ROOT)).replace("\\", "/"),
            "sha256": sha256(METRICS),
            "warning": "same frozen 200-row regression set; not an unseen blind generalization result",
        },
        "runtime_sha256": hash_files(RUNTIME_FILES),
        "config_sha256": hash_files(CONFIG_FILES),
        "dictionary_sha256": dictionary_actual,
        "unit_test_evidence": {
            "command": ".venv/Scripts/python.exe -m unittest discover -s tests -p test_*.py -q",
            "passed": unit_tests_passed,
            "large_dataset_executed": False,
            "external_api_called": False,
        },
        "deferred_after_v1": [
            "scenario extraction effectiveness and standard integration",
            "responsibility complete gold and extraction effectiveness",
            "unknown blind JD evaluation",
            "resume extraction and job matching modules",
        ],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成或校验工程主流程V1冻结记录")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--unit-tests-passed", type=int, default=0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.write and args.verify:
        raise ValueError("--write 和 --verify 不能同时使用")
    if args.verify:
        if not TARGET.exists():
            raise FileNotFoundError(f"冻结记录不存在：{TARGET}")
        frozen = load_json(TARGET)
        passed = int(frozen.get("unit_test_evidence", {}).get("passed") or 0)
        current = build_manifest(passed)
        if current != frozen:
            raise RuntimeError("工程主流程冻结资产已发生变化，应创建新版本而不是覆盖V1")
        print(json.dumps({"status": "verified", "target": str(TARGET)}, ensure_ascii=False))
        return
    manifest = build_manifest(args.unit_tests_passed)
    if args.write:
        if TARGET.exists():
            raise FileExistsError(f"冻结记录已存在，拒绝覆盖：{TARGET}")
        if not manifest["decisions"]["engineering_main_approved"]:
            raise RuntimeError("工程冻结门槛未全部通过")
        TARGET.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": manifest["status"],
        "engineering_main_approved": manifest["decisions"]["engineering_main_approved"],
        "competition_acceptance_approved": manifest["decisions"]["competition_acceptance_approved"],
        "production_alias_switch_approved": manifest["decisions"]["production_alias_switch_approved"],
        "target": str(TARGET),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
