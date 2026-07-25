#!/usr/bin/env python3
"""Verify or mechanically refresh portable hashes for tracked text artifacts."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.common.dictionary_paths import artifact_sha256  # noqa: E402


REGISTRY_PATH = ROOT / "data" / "dictionaries" / "registry.json"
DEVELOPMENT_MANIFEST = ROOT / "data" / "evaluation" / "development" / "manifest.json"
HASH_MODE = "text_lf_v1"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _csv_rows(path: Path) -> int:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return sum(1 for _ in csv.reader(handle)) - 1


def refresh_registry(*, repair: bool) -> list[str]:
    registry = _read_json(REGISTRY_PATH)
    errors: list[str] = []
    if repair:
        registry["hash_mode"] = HASH_MODE
        registry["updated_at"] = "2026-07-25"
    mode = str(registry.get("hash_mode") or "raw")

    for version, entry in registry["versions"].items():
        for kind, metadata in entry["files"].items():
            path = ROOT / metadata["path"]
            if not path.is_file():
                errors.append(f"missing dictionary: {path}")
                continue
            actual = artifact_sha256(path, HASH_MODE if repair else mode)
            if repair:
                metadata["sha256"] = actual
            elif metadata.get("sha256") != actual:
                errors.append(
                    f"dictionary hash mismatch: {version}/{kind}: "
                    f"expected={metadata.get('sha256')} actual={actual}"
                )
        if repair:
            manifest = dict(entry)
            manifest["hash_mode"] = HASH_MODE
            _write_json(
                ROOT / "data" / "dictionaries" / "versions" / version / "manifest.json",
                manifest,
            )

    if repair:
        _write_json(REGISTRY_PATH, registry)
    return errors


def refresh_development_manifest(*, repair: bool) -> list[str]:
    manifest = _read_json(DEVELOPMENT_MANIFEST)
    errors: list[str] = []
    if repair:
        manifest["hash_mode"] = HASH_MODE
        manifest["updated_at"] = "2026-07-25"
    mode = str(manifest.get("hash_mode") or "raw")
    row_total = 0
    for metadata in manifest.get("files", []):
        path = ROOT / metadata["path"]
        if not path.is_file():
            errors.append(f"missing evaluation file: {path}")
            continue
        actual = artifact_sha256(path, HASH_MODE if repair else mode)
        rows = _csv_rows(path)
        row_total += rows
        if repair:
            metadata["sha256"] = actual
            metadata["rows"] = rows
        else:
            if metadata.get("sha256") != actual:
                errors.append(
                    f"evaluation hash mismatch: {metadata['path']}: "
                    f"expected={metadata.get('sha256')} actual={actual}"
                )
            if int(metadata.get("rows", -1)) != rows:
                errors.append(
                    f"evaluation row mismatch: {metadata['path']}: "
                    f"expected={metadata.get('rows')} actual={rows}"
                )
    if repair:
        manifest["total_unique_target_rows"] = row_total
        _write_json(DEVELOPMENT_MANIFEST, manifest)
    elif int(manifest.get("total_unique_target_rows", -1)) != row_total:
        errors.append(
            "development total mismatch: "
            f"expected={manifest.get('total_unique_target_rows')} actual={row_total}"
        )
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repair",
        action="store_true",
        help="rewrite manifests with portable LF-normalized digests",
    )
    args = parser.parse_args()
    errors = refresh_registry(repair=args.repair)
    errors.extend(refresh_development_manifest(repair=args.repair))
    if errors:
        raise SystemExit("\n".join(errors))
    action = "refreshed" if args.repair else "verified"
    print(f"Artifacts {action}: dictionaries and 200-row development set")


if __name__ == "__main__":
    main()
