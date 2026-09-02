"""Final boundary and integrity audit for the completed community review phase."""

from __future__ import annotations

import hashlib
import json
import py_compile
from datetime import datetime, timezone, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def main() -> None:
    t28 = read_json(OUT / "audits" / "V32_T28_story_protocol.json")
    t30 = read_json(OUT / "audits" / "V32_T30_community_task_review.json")
    t34 = read_json(OUT / "audits" / "V32_T34_community_task_review_ingestion.json")
    t35 = read_json(OUT / "audits" / "V32_T35_community_backend_post_human_review.json")
    package = read_json(OUT / "audits" / "V32_T35_community_post_review_package_audit.json")
    comparison = read_json(OUT / "experiments" / "community_algorithms" / "direct_task_comparison_human_reviewed.json")

    parent_rehash = {}
    for relative, registered in t28["frozen_parent_assets"].items():
        path = ROOT / relative
        current_hash = digest(path) if path.exists() else None
        parent_rehash[relative] = {
            "exists": path.exists(),
            "registered_sha256": registered["sha256"],
            "current_sha256": current_hash,
            "match": current_hash == registered["sha256"],
        }

    baseline_workbook = ROOT / t30["workbook"]["path"]
    rule = ROOT / t35["frozen_rule_path"]
    todo = (ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_最终详细TODO.md").read_text(encoding="utf-8")
    results = (ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_执行结果与实验结论.md").read_text(encoding="utf-8")

    scripts = [
        ROOT / "scripts" / "finalize_competition_v3_2_community_post_review.py",
        ROOT / "scripts" / "audit_competition_v3_2_community_post_review_package.py",
        Path(__file__).resolve(),
    ]
    compile_errors = []
    for script in scripts:
        try:
            py_compile.compile(str(script), doraise=True)
        except py_compile.PyCompileError as exc:
            compile_errors.append({"script": str(script.relative_to(ROOT)), "error": str(exc)})

    method_counts = {method: payload["n"] for method, payload in comparison["methods"].items()}
    checks = {
        "t34_ingestion_pass": t34["status"] == "PASS",
        "t35_backend_review_pass": t35["status"] == "PASS",
        "all_t28_frozen_parent_assets_unchanged": all(item["match"] for item in parent_rehash.values()),
        "original_t30_blank_review_workbook_unchanged": digest(baseline_workbook) == t30["workbook"]["sha256"],
        "post_review_rule_hash_matches_decision": digest(rule) == t35["frozen_rule_sha256"],
        "exact_three_methods_each_top20": len(method_counts) == 3 and set(method_counts.values()) == {20},
        "latest_comparison_is_descriptive_only": comparison["descriptive_only"] is True,
        "normalized_new_role_convergence_recorded": comparison["normalized_new_role_convergence"].get("AI Agent工程师", {}).get("method_count") == 3,
        "no_challenger_passed_all_gates": t35["eligible_challengers"] == [],
        "default_backend_not_mutated": t35["default_backend_mutated"] is False,
        "baseline_retained": t35["decision"] == "NO_CLEAR_WINNER_KEEP_BASELINE",
        "human_review_no_longer_pending": t35["human_work_still_required_for_this_review"] is False,
        "package_audit_pass": package["status"] == "PASS" and all(package["checks"].values()),
        "new_scripts_compile": not compile_errors,
        "todo_contains_t34_and_t35_pass": all(text in todo for text in ["V32-T34 | `PASS`", "V32-T35 | `PASS`"]),
        "results_document_uses_latest_metrics": "0.05、0.05、0.10" in results and "0.430677、0.500000、0.394138" in results,
        "partial_2026_boundary_retained": "2026-03-10" in (OUT / "story" / "community_algorithm_post_human_review_addendum.md").read_text(encoding="utf-8"),
    }
    readiness = "COMMUNITY_DIRECT_REVIEW_COMPLETE_BASELINE_RETAINED" if all(checks.values()) else "COMMUNITY_POST_REVIEW_AUDIT_FAILED"
    audit = {
        "schema_version": "career_starmap_competition_v3_2_community_post_review_final_audit_v1",
        "task_id": "V32-T35",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now_iso(),
        "readiness_label": readiness,
        "checks": checks,
        "method_counts": method_counts,
        "parent_rehash": parent_rehash,
        "compile_errors": compile_errors,
        "package": {
            "path": package["package_path"],
            "file_count_excluding_manifest": package["file_count_excluding_manifest"],
            "manifest_sha256": package["manifest_sha256"],
        },
        "final_decision": t35["decision"],
        "default_backend": t35["default_backend_after_review"],
        "remaining_boundary": "The review task is complete. Publication of NEW role names and any future default-backend migration remain human-gated; 2026 is still partial through 2026-03-10.",
    }
    target = OUT / "audits" / "V32_T35_community_post_review_final_audit.json"
    target.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "task_id": audit["task_id"],
        "status": audit["status"],
        "readiness_label": readiness,
        "checks": checks,
        "parent_drift_count": sum(not item["match"] for item in parent_rehash.values()),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
