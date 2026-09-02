#!/usr/bin/env python3
"""Register the bounded V32-T28 through V32-T33 story-enhancement phase."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "config" / "competition_v3_2_story_protocol.json"
OUT = ROOT / "outputs" / "competition_v3_2"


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
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    parents = {}
    for relative in protocol["frozen_parent_assets"]:
        path = ROOT / relative
        parents[relative] = {
            "exists": path.is_file(),
            "bytes": path.stat().st_size if path.is_file() else None,
            "sha256": sha256(path) if path.is_file() else None,
        }
    boundaries = protocol["hard_boundaries"]
    checks = {
        "all_frozen_parent_assets_exist": all(row["exists"] for row in parents.values()),
        "scope_excludes_other_team_modules": len(protocol["scope_out"]) == 5,
        "human_labels_cannot_be_fabricated_or_transferred": boundaries["fabricate_or_transfer_human_task_labels"] is False,
        "frozen_candidate_and_backend_writes_forbidden": (
            boundaries["modify_frozen_candidates_or_scores"] is False
            and boundaries["change_default_community_backend"] is False
        ),
        "partial_year_and_raw_responsibility_claims_bounded": (
            boundaries["represent_partial_2026_as_full_year"] is False
            and boundaries["represent_raw_responsibility_snippets_as_normalized_ground_truth"] is False
        ),
        "every_followup_task_requires_audit": protocol["task_sequence"] == [
            "V32-T28", "V32-T29", "V32-T30", "V32-T31", "V32-T32", "V32-T33"
        ],
    }
    payload = {
        "schema_version": "career_starmap_competition_v3_2_story_registration_v1",
        "task_id": "V32-T28",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "protocol_path": PROTOCOL.relative_to(ROOT).as_posix(),
        "protocol_sha256": sha256(PROTOCOL),
        "frozen_parent_assets": parents,
        "checks": checks,
        "boundary_summary": protocol["hard_boundaries"],
    }
    write_json(OUT / "manifests" / "V32_T28_story_parent_manifest.json", payload)
    write_json(OUT / "audits" / "V32_T28_story_protocol.json", payload)
    print(json.dumps({"task_id": "V32-T28", "status": payload["status"], "checks": checks}, ensure_ascii=False, indent=2))
    if payload["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
