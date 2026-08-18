#!/usr/bin/env python3
"""Refresh and verify the v3.2 competition package manifest."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"
PACKAGE = OUT / "competition_package"
MANIFEST = PACKAGE / "11_audit_manifest" / "package_manifest.json"
FINAL = OUT / "audits" / "V32_T27_final_delivery.json"
FINAL_MANIFEST = OUT / "manifests" / "V32_T27_final_delivery.json"
PACKAGE_FINAL = PACKAGE / "11_audit_manifest" / "V32_T27_final_delivery.json"
AUDIT = OUT / "audits" / "V32_T27_package_manifest_audit.json"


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
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    final = json.loads(FINAL.read_text(encoding="utf-8"))
    final.pop("package_manifest_sha256", None)
    final.pop("package_file_count_before_final_manifest", None)
    final["package_manifest_policy"] = "Inventory every package file except package_manifest.json itself."
    final["package_file_count_excluding_manifest"] = len(
        [path for path in PACKAGE.rglob("*") if path.is_file() and path != MANIFEST]
    )
    write_json(FINAL, final)
    write_json(FINAL_MANIFEST, final)
    write_json(PACKAGE_FINAL, final)

    files = sorted(path for path in PACKAGE.rglob("*") if path.is_file() and path != MANIFEST)
    final["package_file_count_excluding_manifest"] = len(files)
    write_json(FINAL, final)
    write_json(FINAL_MANIFEST, final)
    write_json(PACKAGE_FINAL, final)
    manifest = {
        "schema_version": "career_starmap_competition_v3_2_package_manifest_v2",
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
        for path in PACKAGE.rglob("*")
        if path.is_file() and path != MANIFEST
    }
    missing = sorted(set(registered) - set(actual))
    unregistered = sorted(set(actual) - set(registered))
    mismatched = sorted(
        name for name, path in actual.items()
        if name in registered and sha256(path) != registered[name]["sha256"]
    )
    checks = {
        "final_delivery_is_in_manifest": PACKAGE_FINAL.relative_to(PACKAGE).as_posix() in registered,
        "missing_registered_files_zero": not missing,
        "unregistered_files_zero_excluding_manifest": not unregistered,
        "hash_mismatches_zero": not mismatched,
        "final_readiness_remains_pass": final.get("status") == "PASS",
    }
    audit = {
        "schema_version": "career_starmap_competition_v3_2_package_manifest_audit_v1",
        "task_id": "V32-T27",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "package_file_count_excluding_manifest": len(actual),
        "manifest_sha256": sha256(MANIFEST),
        "checks": checks,
        "missing": missing,
        "unregistered": unregistered,
        "hash_mismatches": mismatched,
    }
    write_json(AUDIT, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
