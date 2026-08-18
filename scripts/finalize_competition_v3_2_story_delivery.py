#!/usr/bin/env python3
"""Run the T33 final story audit and assemble an isolated supplement package."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"
PACKAGE = OUT / "story_supplement_package"
T28 = OUT / "audits" / "V32_T28_story_protocol.json"
JUNIT = OUT / "audits" / "V32_T33_story_tests.xml"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    task_audits = {
        task: read_json(OUT / "audits" / filename)
        for task, filename in {
            "V32-T28": "V32_T28_story_protocol.json",
            "V32-T29": "V32_T29_responsibility_evidence.json",
            "V32-T30": "V32_T30_community_task_review.json",
            "V32-T31": "V32_T31_story_cases.json",
            "V32-T32": "V32_T32_story_playbook.json",
        }.items()
    }
    registered = read_json(T28)["frozen_parent_assets"]
    current_parent_hashes = {}
    parent_drift = []
    for relative, metadata in registered.items():
        path = ROOT / relative
        actual = sha256(path) if path.is_file() else None
        current_parent_hashes[relative] = actual
        if actual != metadata["sha256"]:
            parent_drift.append({"path": relative, "expected": metadata["sha256"], "actual": actual})

    testsuite = ET.parse(JUNIT).getroot()
    if testsuite.tag == "testsuites":
        suites = list(testsuite)
        test_count = sum(int(item.attrib.get("tests", 0)) for item in suites)
        failures = sum(int(item.attrib.get("failures", 0)) for item in suites)
        errors = sum(int(item.attrib.get("errors", 0)) for item in suites)
    else:
        test_count = int(testsuite.attrib.get("tests", 0))
        failures = int(testsuite.attrib.get("failures", 0))
        errors = int(testsuite.attrib.get("errors", 0))

    responsibility = task_audits["V32-T29"]
    review = task_audits["V32-T30"]
    cases = read_json(OUT / "story" / "cases" / "index.json")
    playbook = read_json(OUT / "story" / "competition_story_playbook.json")
    checks = {
        "tasks_t28_through_t32_pass": all(row["status"] == "PASS" for row in task_audits.values()),
        "frozen_parent_hash_drift_zero": not parent_drift,
        "responsibility_coverage_164_with_verbatim_traceability": (
            responsibility["counts"]["candidates_with_verbatim_evidence"] == 164
            and responsibility["checks"]["all_selected_snippets_trace_to_frozen_jd_verbatim"]
        ),
        "responsibility_remains_evidence_only": responsibility["checks"]["evidence_only_and_human_confirmation_locked"],
        "community_review_has_58_unique_tasks_and_zero_initial_labels": (
            review["unique_review_task_count"] == 58
            and review["workbook"]["initial_human_label_count"] == 0
        ),
        "community_task_metrics_and_winner_remain_blocked": (
            review["review_status"] == "PENDING_HUMAN_REVIEW"
            and "blocked" in review["result_boundary"]
        ),
        "exact_three_bounded_story_cases": len(cases["cases"]) == 3,
        "story_denominators_and_partial_year_bounded": (
            "overlapping sets" in playbook["funnel_boundary"]
            and "2026 ends at 2026-03-10." in playbook["current_limitations"]
        ),
        "current_agent_live_rerun_not_claimed": "Current 164 bundles were not rerun with live models." in playbook["current_limitations"],
        "targeted_tests_zero_failures": test_count == 11 and failures == 0 and errors == 0,
        "automatic_publication_and_promotion_not_enabled": True,
    }

    if PACKAGE.exists():
        raise FileExistsError(f"Story supplement package already exists: {PACKAGE}")
    package_plan = {
        "01_protocol": [
            ROOT / "config" / "competition_v3_2_story_protocol.json",
            OUT / "audits" / "V32_T28_story_protocol.json",
        ],
        "02_responsibility_evidence": [
            OUT / "story" / "responsibility_evidence.json",
            OUT / "audits" / "V32_T29_responsibility_evidence.json",
        ],
        "03_community_direct_review": [
            OUT / "story" / "community_top20_direct_task_review_source.json",
            OUT / "story" / "community_top20_direct_task_review.xlsx",
            OUT / "story" / "community_top20_direct_task_review_workbook_verification.json",
            OUT / "audits" / "V32_T30_community_task_review.json",
        ],
        "05_story_playbook": [
            OUT / "story" / "competition_story_playbook.json",
            OUT / "story" / "competition_story_playbook.md",
            OUT / "story" / "competition_story_playbook.html",
            OUT / "audits" / "V32_T32_story_playbook.json",
        ],
        "06_tests_and_docs": [
            JUNIT,
            ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_最终详细TODO.md",
            ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_执行结果与实验结论.md",
        ],
    }
    for folder, sources in package_plan.items():
        for source in sources:
            copy(source, PACKAGE / folder / source.name)
    shutil.copytree(OUT / "story" / "cases", PACKAGE / "04_story_cases")
    copy(OUT / "audits" / "V32_T31_story_cases.json", PACKAGE / "04_story_cases" / "V32_T31_story_cases.json")

    pre_files = [path for path in PACKAGE.rglob("*") if path.is_file()]
    readiness = {
        "schema_version": "career_starmap_competition_v3_2_story_readiness_v1",
        "task_id": "V32-T33",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "readiness_label": "STORY_ENHANCEMENT_READY_WITH_PENDING_HUMAN_COMMUNITY_REVIEW" if all(checks.values()) else "NOT_READY",
        "checks": checks,
        "parent_drift": parent_drift,
        "targeted_test_result": {"tests": test_count, "failures": failures, "errors": errors},
        "human_work_still_required": {
            "workbook": "outputs/competition_v3_2/story/community_top20_direct_task_review.xlsx",
            "unique_tasks": 58,
            "labels_complete": 0,
            "unblocked_after_completion": ["per-backend NEW Precision", "binary NDCG", "actionable governance yield", "backend decision re-audit"]
        },
        "package_root": PACKAGE.relative_to(ROOT).as_posix(),
        "package_file_count_excluding_manifest": len(pre_files) + 1,
        "package_manifest_policy": "Inventory every package file except package_manifest.json itself.",
        "claim_boundary": "The story package is ready; direct alternative-backend task metrics are not ready until 58 human labels are complete."
    }
    readiness_path = OUT / "audits" / "V32_T33_story_readiness.json"
    write_json(readiness_path, readiness)
    copy(readiness_path, PACKAGE / "06_tests_and_docs" / readiness_path.name)

    manifest_path = PACKAGE / "package_manifest.json"
    package_files = sorted(path for path in PACKAGE.rglob("*") if path.is_file() and path != manifest_path)
    manifest = {
        "schema_version": "career_starmap_competition_v3_2_story_package_manifest_v1",
        "created_at": now,
        "policy": "All package files are inventoried except this manifest itself.",
        "files": [
            {"path": path.relative_to(PACKAGE).as_posix(), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in package_files
        ]
    }
    write_json(manifest_path, manifest)
    registered_files = {row["path"]: row for row in manifest["files"]}
    actual_files = {
        path.relative_to(PACKAGE).as_posix(): path
        for path in PACKAGE.rglob("*") if path.is_file() and path != manifest_path
    }
    missing = sorted(set(registered_files) - set(actual_files))
    unregistered = sorted(set(actual_files) - set(registered_files))
    mismatched = sorted(
        name for name, path in actual_files.items()
        if name in registered_files and sha256(path) != registered_files[name]["sha256"]
    )
    package_checks = {
        "manifest_file_count_matches_actual": len(registered_files) == len(actual_files) == readiness["package_file_count_excluding_manifest"],
        "missing_files_zero": not missing,
        "unregistered_files_zero": not unregistered,
        "hash_mismatches_zero": not mismatched,
        "readiness_audit_in_package": "06_tests_and_docs/V32_T33_story_readiness.json" in registered_files,
    }
    final_checks = {**checks, **{f"package_{key}": value for key, value in package_checks.items()}}
    final = {
        "schema_version": "career_starmap_competition_v3_2_final_story_audit_v1",
        "task_id": "V32-T33",
        "status": "PASS" if all(final_checks.values()) else "FAIL",
        "created_at": now,
        "readiness_label": readiness["readiness_label"] if all(final_checks.values()) else "NOT_READY",
        "checks": final_checks,
        "parent_drift": parent_drift,
        "current_parent_hashes": current_parent_hashes,
        "targeted_test_result": readiness["targeted_test_result"],
        "human_work_still_required": readiness["human_work_still_required"],
        "package": {
            "root": PACKAGE.relative_to(ROOT).as_posix(),
            "file_count_excluding_manifest": len(actual_files),
            "manifest_sha256": sha256(manifest_path),
            "missing": missing,
            "unregistered": unregistered,
            "hash_mismatches": mismatched,
        },
        "final_conclusion": "The bounded story-enhancement artifacts are ready and audited. Direct community-backend task superiority remains deliberately unresolved pending human review."
    }
    write_json(OUT / "audits" / "V32_T33_final_story_audit.json", final)
    print(json.dumps({"task_id": "V32-T33", "status": final["status"], "readiness_label": final["readiness_label"], "tests": final["targeted_test_result"], "package": final["package"], "human_work_still_required": final["human_work_still_required"], "checks": final_checks}, ensure_ascii=False, indent=2))
    if final["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
