#!/usr/bin/env python3
"""Build V32-T22's four-class role-boundary evidence without changing 5D."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
EVIDENCE = PARENT / "discovery_current" / "JD证据表.json"
STABILITY = OUT / "experiments" / "stability" / "candidate_stability.json"
CONSENSUS = OUT / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json"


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


def main() -> None:
    original_hash = sha256(CANDIDATES)
    candidates = read_json(CANDIDATES)
    evidence_by_legacy = defaultdict(list)
    for row in read_json(EVIDENCE):
        evidence_by_legacy[row["candidate_id"]].append(row)
    stability = {row["stable_candidate_id"]: row for row in read_json(STABILITY)["candidates"]}
    consensus = {row["stable_candidate_id"]: row for row in read_json(CONSENSUS)["candidates"]}
    rows = []
    for candidate in candidates:
        stable_id = candidate["stable_candidate_id"]
        evidence = evidence_by_legacy[candidate["candidate_id"]]
        evidence_types = Counter(row.get("evidence_type") for row in evidence)
        title = candidate.get("role_title_evidence") or {}
        repeated_titles = title.get("repeated_cross_company_titles") or []
        existing_match = candidate.get("existing_position_title_match") or {}
        support = candidate.get("score_diagnostics") or {}
        skill_novelty = candidate.get("skill_novelty")
        rows.append({
            "stable_candidate_id": stable_id,
            "evidence_only_not_overall_score": True,
            "skill_boundary": {
                "skill_novelty": skill_novelty,
                "required_skills": candidate.get("required_skills") or [],
                "bonus_skills": candidate.get("bonus_skills") or [],
                "nearest_existing_role_by_skill": candidate.get("nearest_existing_role_by_skill"),
                "source_field": "existing frozen SkillNovelty; unchanged",
            },
            "responsibility_boundary": {
                "core_responsibility_count": len(candidate.get("core_responsibilities") or []),
                "responsibility_evidence_count": evidence_types.get("职责", 0) + evidence_types.get("responsibility", 0),
                "difference_summary": candidate.get("difference_from_existing_job"),
                "status": "PRESENT" if candidate.get("core_responsibilities") else "MISSING_EXPLICIT_RESPONSIBILITY",
            },
            "title_boundary": {
                "cross_company_repeated_title_count": len(repeated_titles),
                "role_title_evidence_passed": bool(title.get("role_title_evidence_passed")),
                "existing_position_title_collision": bool(existing_match),
                "existing_position_title_match": existing_match,
                "status": "EXISTING_TITLE_COLLISION" if existing_match else "CANDIDATE_TITLE_EVIDENCE" if repeated_titles else "NO_REPEATED_TITLE_EVIDENCE",
            },
            "combination_boundary": {
                "independent_text_support": support.get("independent_text_support"),
                "independent_enterprise_support": support.get("independent_enterprise_support"),
                "required_skill_count": len(candidate.get("required_skills") or []),
                "community_stability": stability[stable_id]["community_stability"],
                "stability_level": stability[stable_id]["stability_level"],
                "consensus_algorithm_count": consensus[stable_id]["consensus_algorithm_count"],
                "cross_algorithm_stable": consensus[stable_id]["cross_algorithm_stable"],
                "status": "MULTI_SIGNAL_SUPPORTED" if consensus[stable_id]["cross_algorithm_stable"] and int(support.get("independent_enterprise_support") or 0) >= 2 else "LIMITED_MULTI_SIGNAL_SUPPORT",
            },
        })
    checks = {
        "all_164_candidates_covered": len(rows) == 164,
        "four_boundary_classes_present": all(set(row) >= {"skill_boundary", "responsibility_boundary", "title_boundary", "combination_boundary"} for row in rows),
        "skill_novelty_not_recomputed": all(row["skill_boundary"]["source_field"] == "existing frozen SkillNovelty; unchanged" for row in rows),
        "not_added_to_overall_score": all(row["evidence_only_not_overall_score"] for row in rows),
        "source_candidates_unchanged": original_hash == sha256(CANDIDATES),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    payload = {
        "schema_version": "career_starmap_competition_v3_2_role_novelty_evidence_v1",
        "task_id": "V32-T22", "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "formula_policy": "No aggregate RoleNovelty scalar is introduced in v3.2; the four components remain inspectable evidence.",
        "candidates": rows,
        "summary": {
            "responsibility_present": sum(row["responsibility_boundary"]["status"] == "PRESENT" for row in rows),
            "existing_title_collisions": sum(row["title_boundary"]["existing_position_title_collision"] for row in rows),
            "multi_signal_supported": sum(row["combination_boundary"]["status"] == "MULTI_SIGNAL_SUPPORTED" for row in rows),
        },
        "checks": checks,
    }
    write_json(OUT / "role_novelty" / "role_novelty_evidence.json", payload)
    write_json(OUT / "audits" / "V32_T22_role_novelty.json", payload)
    print(json.dumps({"task_id": "V32-T22", "status": status, "summary": payload["summary"], "checks": checks}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
