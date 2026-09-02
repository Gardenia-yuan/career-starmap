#!/usr/bin/env python3
"""Refresh final docs in the story supplement and verify its complete manifest."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"
PACKAGE = OUT / "story_supplement_package"
MANIFEST = PACKAGE / "package_manifest.json"
FINAL = OUT / "audits" / "V32_T33_final_story_audit.json"
DOCS = [
    ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_最终详细TODO.md",
    ROOT / "docs" / "project_docs" / "plans" / "Career_Starmap_v3.2_Competition_执行结果与实验结论.md",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for source in DOCS:
        shutil.copy2(source, PACKAGE / "06_tests_and_docs" / source.name)
    files = sorted(path for path in PACKAGE.rglob("*") if path.is_file() and path != MANIFEST)
    manifest = {
        "schema_version": "career_starmap_competition_v3_2_story_package_manifest_v1",
        "created_at": now,
        "policy": "All package files are inventoried except this manifest itself.",
        "files": [
            {"path": path.relative_to(PACKAGE).as_posix(), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in files
        ],
    }
    write_json(MANIFEST, manifest)
    registered = {row["path"]: row for row in manifest["files"]}
    actual = {
        path.relative_to(PACKAGE).as_posix(): path
        for path in PACKAGE.rglob("*") if path.is_file() and path != MANIFEST
    }
    missing = sorted(set(registered) - set(actual))
    unregistered = sorted(set(actual) - set(registered))
    mismatched = sorted(
        name for name, path in actual.items()
        if name in registered and sha256(path) != registered[name]["sha256"]
    )
    checks = {
        "file_count_matches": len(registered) == len(actual) == 25,
        "missing_zero": not missing,
        "unregistered_zero": not unregistered,
        "hash_mismatches_zero": not mismatched,
        "final_todo_is_pass_version": "| V32-T33 | 最终叙事一致性审计 | final story audit、package supplement | `PASS` |" in DOCS[0].read_text(encoding="utf-8"),
        "results_doc_contains_story_phase": "STORY_ENHANCEMENT_READY_WITH_PENDING_HUMAN_COMMUNITY_REVIEW" in DOCS[1].read_text(encoding="utf-8"),
    }
    final = json.loads(FINAL.read_text(encoding="utf-8"))
    final["refreshed_at"] = now
    final["checks"].update({f"package_refresh_{key}": value for key, value in checks.items()})
    final["package"].update({
        "file_count_excluding_manifest": len(actual),
        "manifest_sha256": sha256(MANIFEST),
        "missing": missing,
        "unregistered": unregistered,
        "hash_mismatches": mismatched,
    })
    final["status"] = "PASS" if all(final["checks"].values()) else "FAIL"
    write_json(FINAL, final)
    audit = {
        "schema_version": "career_starmap_competition_v3_2_story_package_audit_v1",
        "task_id": "V32-T33",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "package_file_count_excluding_manifest": len(actual),
        "manifest_sha256": sha256(MANIFEST),
        "checks": checks,
        "missing": missing,
        "unregistered": unregistered,
        "hash_mismatches": mismatched,
    }
    write_json(OUT / "audits" / "V32_T33_story_package_audit.json", audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS" or final["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
