from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


STANDARD_FIELDS = [
    "standard_id", "standard_name", "label_type", "category_id", "category_name",
    "definition", "boundary_notes", "status", "confidence", "created_phase",
    "created_round", "created_by", "total_jd_count", "member_item_count",
    "alias_count", "source_standard_id", "migrated_at", "label_types",
    "merged_standard_count", "merged_standard_ids", "structure_review_status", "updated_at",
]
ALIAS_FIELDS = [
    "alias_id", "standard_id", "alias_name", "normalized_key", "alias_type",
    "language", "confidence", "source", "status", "created_at",
]
RELATION_FIELDS = [
    "relation_id", "source_standard_id", "relation_type", "target_standard_id",
    "confidence", "evidence", "created_by", "status", "created_at", "review_record_id",
]


def clean(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def norm(value: Any) -> str:
    return clean(value).casefold()


def stable_id(prefix: str, *parts: str) -> str:
    payload = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(payload).hexdigest()[:18].upper()}"


def write_csv(path: Path, fields: list[str], rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="将人工审核技能 JSON 物化为主流程兼容字典包")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    source = args.source.resolve()
    base_dir = args.base_dir.resolve()
    output_dir = args.output_dir.resolve()
    payload = json.loads(source.read_text(encoding="utf-8"))
    skills = payload.get("skills") or []
    if not isinstance(skills, list) or not skills:
        raise ValueError("技能字典缺少非空 skills 数组")

    ids = [clean(row.get("standard_skill_id")) for row in skills]
    names = [clean(row.get("standard_skill_name")) for row in skills]
    if any(not value for value in ids) or len(ids) != len(set(ids)):
        raise ValueError("技能标准 ID 缺失或重复")
    if any(not value for value in names):
        raise ValueError("技能标准名称缺失")

    now = datetime.now(timezone.utc).isoformat()
    # 人工 RENAME 可能把多个旧标准改成同一个名称。标准名称是下游字典的
    # 唯一键；若不在这里折叠，同一技能会因 ID 不同被评测成一对 FP/FN。
    # 优先保留明确 KEEP 的既有标准，其余同名记录作为 legacy ID 合并。
    name_groups: dict[str, list[dict[str, Any]]] = {}
    for row in skills:
        name_groups.setdefault(norm(row.get("standard_skill_name")), []).append(row)

    merged_skills: list[dict[str, Any]] = []
    duplicate_name_redirects: dict[str, str] = {}
    for group in name_groups.values():
        ranked = sorted(
            enumerate(group),
            key=lambda item: (
                0 if clean(item[1].get("edit_decision")) == "KEEP" else 1,
                0 if clean(item[1].get("status")) not in {"candidate", "pending"} else 1,
                item[0],
            ),
        )
        canonical = deepcopy(ranked[0][1])
        canonical_id = clean(canonical["standard_skill_id"])
        aliases = list(canonical.get("aliases") or [])
        legacy_ids = list(canonical.get("legacy_ids") or [])
        relations = list(canonical.get("relations") or [])
        for _, duplicate in ranked[1:]:
            duplicate_id = clean(duplicate["standard_skill_id"])
            duplicate_name_redirects[duplicate_id] = canonical_id
            legacy_ids.extend([duplicate_id, *(duplicate.get("legacy_ids") or [])])
            aliases.extend(duplicate.get("aliases") or [])
            relations.extend(duplicate.get("relations") or [])
        canonical["aliases"] = list(dict.fromkeys(clean(value) for value in aliases if clean(value)))
        canonical["legacy_ids"] = list(
            dict.fromkeys(clean(value) for value in legacy_ids if clean(value) and clean(value) != canonical_id)
        )
        canonical["relations"] = relations
        merged_skills.append(canonical)

    skills = merged_skills
    by_id = {clean(row["standard_skill_id"]): row for row in skills}
    legacy_to_current: dict[str, str] = {}
    for standard_id, row in by_id.items():
        for legacy_id in row.get("legacy_ids") or []:
            legacy_id = clean(legacy_id)
            if legacy_id and legacy_id != standard_id:
                legacy_to_current[legacy_id] = standard_id
    legacy_to_current.update(duplicate_name_redirects)

    output_dir.mkdir(parents=True, exist_ok=True)
    canonical_source = output_dir / source.name
    canonical_payload = deepcopy(payload)
    canonical_payload["skills"] = skills
    canonical_payload.setdefault("metadata", {})["duplicate_standard_name_groups_folded"] = sum(
        1 for group in name_groups.values() if len(group) > 1
    )
    canonical_payload["metadata"]["duplicate_standard_ids_redirected"] = len(duplicate_name_redirects)
    canonical_source.write_text(
        json.dumps(canonical_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    standard_rows = []
    alias_rows = []
    relation_rows = []
    reviewed_skills: dict[str, dict[str, Any]] = {}
    reviewed_synonyms: dict[str, list[str]] = {}
    seen_alias_keys: set[tuple[str, str]] = set()
    for standard_id, row in by_id.items():
        standard_name = clean(row["standard_skill_name"])
        aliases = [clean(value) for value in row.get("aliases") or [] if clean(value)]
        aliases = list(dict.fromkeys(value for value in aliases if norm(value) != norm(standard_name)))
        decision = clean(row.get("edit_decision")) or "PENDING"
        status = clean(row.get("status")) or "candidate"
        standard_rows.append({
            "standard_id": standard_id,
            "standard_name": standard_name,
            "label_type": clean(row.get("label_type")),
            "category_id": stable_id("CAT", clean(row.get("category_name"))),
            "category_name": clean(row.get("category_name")),
            "definition": clean(row.get("definition")),
            "boundary_notes": clean(row.get("boundary_notes")),
            "status": status,
            "confidence": "1.0" if decision in {"KEEP", "RENAME", "SPLIT"} else "0.8",
            "created_phase": "human_review_applied",
            "created_round": "R1",
            "created_by": "skill_dictionary_review_workflow",
            "member_item_count": len(aliases) + 1,
            "alias_count": len(aliases),
            "source_standard_id": standard_id,
            "label_types": clean(row.get("label_type")),
            "merged_standard_count": len(row.get("legacy_ids") or []) + 1,
            "merged_standard_ids": "|".join([standard_id, *(row.get("legacy_ids") or [])]),
            "structure_review_status": decision,
            "updated_at": now,
        })
        reviewed_skills[standard_name] = {
            "standard_id": standard_id,
            "category": clean(row.get("category_name")),
            "label_type": clean(row.get("label_type")),
            "definition": clean(row.get("definition")),
            "boundary_notes": clean(row.get("boundary_notes")),
            "direct_match_enabled": (
                clean(row.get("label_type")) == "hard_skill"
                and status not in {"broad_generic", "inactive", "removed"}
            ),
            "review_decision": decision,
            "source_version": "skill_dictionary_human_editable_final_no_redirects_review_applied",
        }
        reviewed_synonyms[standard_name] = aliases
        for alias in aliases:
            key = (standard_id, norm(alias))
            if key in seen_alias_keys:
                continue
            seen_alias_keys.add(key)
            alias_rows.append({
                "alias_id": stable_id("ALIAS_R1", standard_id, norm(alias)),
                "standard_id": standard_id,
                "alias_name": alias,
                "normalized_key": norm(alias),
                "alias_type": "human_reviewed_alias",
                "confidence": "1.0" if decision != "PENDING" else "0.8",
                "source": "review_applied_json",
                "status": "active",
                "created_at": now,
            })
        for relation in row.get("relations") or []:
            target = legacy_to_current.get(
                clean(relation.get("target_skill_id")), clean(relation.get("target_skill_id"))
            )
            if target not in by_id or target == standard_id:
                continue
            relation_type = clean(relation.get("relation_type")) or "RELATED"
            relation_rows.append({
                "relation_id": stable_id("REL_R1", standard_id, relation_type, target),
                "source_standard_id": standard_id,
                "relation_type": relation_type,
                "target_standard_id": target,
                "confidence": "0.9",
                "evidence": clean(relation.get("target_skill_name")),
                "created_by": "review_applied_json",
                "status": "approved",
                "created_at": now,
            })

    write_csv(output_dir / "standard_skills.csv", STANDARD_FIELDS, standard_rows)
    write_csv(output_dir / "skill_aliases.csv", ALIAS_FIELDS, alias_rows)
    write_csv(output_dir / "skill_relations.csv", RELATION_FIELDS, relation_rows)

    redirect_fields = ["old_standard_id", "new_standard_id", "reason", "approved_by", "approved_at", "status"]
    write_csv(output_dir / "standard_redirects.csv", redirect_fields, (
        {
            "old_standard_id": old,
            "new_standard_id": new,
            "reason": "folded_reviewed_legacy_id",
            "approved_by": "review_applied_json",
            "approved_at": now,
            "status": "active",
        }
        for old, new in sorted(legacy_to_current.items())
    ))

    # Keep audited contextual/decomposition assets, but remove rows that point to
    # standards no longer present after redirect folding.
    shutil.copy2(base_dir / "surface_match_policies.csv", output_dir / "surface_match_policies.csv")
    decomposition = []
    for row in read_csv(base_dir / "expression_decomposition_rules.csv"):
        targets = [legacy_to_current.get(value, value) for value in clean(row.get("component_standard_ids")).split("|") if value]
        if targets and all(value in by_id for value in targets):
            row["component_standard_ids"] = "|".join(dict.fromkeys(targets))
            decomposition.append(row)
    if decomposition:
        write_csv(output_dir / "expression_decomposition_rules.csv", list(decomposition[0]), decomposition)

    mappings = []
    for row in read_csv(base_dir / "skill_mappings.csv"):
        target = legacy_to_current.get(clean(row.get("standard_id")), clean(row.get("standard_id")))
        if target in by_id:
            row["standard_id"] = target
            mappings.append(row)
    if mappings:
        write_csv(output_dir / "skill_mappings.csv", list(mappings[0]), mappings)

    reviewed = {
        "dictionary_version": "main_pipeline_candidate_v2_skill_review_applied",
        "source_version": payload.get("metadata", {}).get("dictionary_version", ""),
        "candidate_status": "human_review_applied_with_pending_items_retained",
        "skills": reviewed_skills,
        "skill_synonyms": reviewed_synonyms,
        "skill_implications": {},
        "skill_semantic_only_aliases": {},
    }
    (output_dir / "skill_dict.reviewed.json").write_text(
        json.dumps(reviewed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    manifest = {
        "version": "main_pipeline_candidate_v2_skill_review_applied",
        "source": str(source),
        "source_sha256": sha256(source),
        "generated_at": now,
        "standard_count": len(standard_rows),
        "alias_count": len(alias_rows),
        "legacy_redirect_count": len(legacy_to_current),
        "duplicate_standard_name_groups_folded": sum(1 for group in name_groups.values() if len(group) > 1),
        "duplicate_standard_ids_redirected": len(duplicate_name_redirects),
        "relation_count": len(relation_rows),
        "review_decisions": dict(Counter(clean(row.get("edit_decision")) or "PENDING" for row in skills)),
        "policy": "review state retained; local publication remains subject to contextual surface gates",
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
