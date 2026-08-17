"""Adapters for the evidence-constrained job-definition RAG service."""

from __future__ import annotations

from typing import Any, Mapping

from .contracts import canonical_normalized_jd
from .lineage import LineageCrosswalk, stable_lineage_id


VERIFIED_STATUSES = {"已验证", "已批准", "verified", "approved", "supported"}


def _is_verified(value: Any) -> bool:
    return str(value or "").casefold() in {
        status.casefold() for status in VERIFIED_STATUSES
    }


def normalized_jd_to_rag_record(record: Mapping[str, Any]) -> dict[str, Any]:
    canonical = canonical_normalized_jd(record)
    lineage = LineageCrosswalk.from_normalized(canonical)
    return {
        "evidence_id": lineage.evidence_id,
        "title": canonical["standard_job_name"],
        "description": canonical["cleaned_description"],
        "company": canonical.get("company") or "",
        "city": canonical.get("city") or "",
        "published_at": canonical.get("published_at") or "",
        "year": str(canonical["year"]),
        "provider": canonical.get("source_platform") or "",
        "source_file": canonical.get("source_file") or "main-normalized-jsonl",
        "source_row": int(canonical.get("source_row") or 0),
        "source_type": "JD",
        "lineage": lineage.to_dict(),
    }


def _claim_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return str(value.get("text") or value.get("name") or "").strip()
    return ""


def rag_definition_to_graph_payload(definition: Mapping[str, Any]) -> dict[str, Any]:
    role_name = str(definition.get("role_name") or "").strip()
    if not role_name:
        raise ValueError("RAG definition is missing role_name")
    position_key = stable_lineage_id("position", role_name)
    nodes: list[dict[str, Any]] = [
        {
            "label": "Position",
            "key": position_key,
            "properties": {
                "name": role_name,
                "generation_mode": definition.get("generation_mode"),
                "validation_policy": definition.get("validation_policy"),
                "evidence_summary": definition.get("evidence_summary") or {},
                "candidate_governance": dict(
                    definition.get("candidate_governance") or {}
                ),
            },
        }
    ]
    relationships: list[dict[str, Any]] = []

    for category, items in (
        ("required", definition.get("required_skills") or []),
        ("bonus", definition.get("bonus_skills") or []),
    ):
        for item in items:
            if isinstance(item, str):
                item = {"skill": item, "status": "待审核"}
            skill = str(item.get("skill") or "").strip()
            if not skill:
                continue
            status = str(item.get("status") or "待审核")
            skill_key = stable_lineage_id("skill", skill)
            nodes.append(
                {
                    "label": "Skill",
                    "key": skill_key,
                    "properties": {"name": skill},
                }
            )
            relation_type = (
                "REQUIRES" if category == "required" else "BONUS_SKILL"
            )
            if not _is_verified(status):
                relation_type = f"CANDIDATE_{relation_type}"
            relationships.append(
                {
                    "type": relation_type,
                    "from": {"label": "Position", "key": position_key},
                    "to": {"label": "Skill", "key": skill_key},
                    "properties": {
                        "status": status,
                        "confidence": item.get("confidence"),
                        "skill_level": item.get("minimum_level")
                        or item.get("level")
                        or "unknown",
                        "evidence_ids": list(item.get("evidence_ids") or []),
                        "snippets": list(item.get("snippets") or []),
                    },
                }
            )

    for label, relation_type, values in (
        ("Responsibility", "HAS_RESPONSIBILITY", definition.get("core_responsibilities") or []),
        ("Scenario", "APPLIES_IN", definition.get("typical_scenarios") or []),
    ):
        for value in values:
            name = _claim_text(value)
            if not name:
                continue
            key = stable_lineage_id(label.lower(), name)
            properties = dict(value) if isinstance(value, Mapping) else {"text": name}
            properties.setdefault("name", name)
            properties.setdefault("status", "待审核")
            nodes.append({"label": label, "key": key, "properties": properties})
            effective_relation_type = (
                relation_type
                if _is_verified(properties.get("status"))
                else f"CANDIDATE_{relation_type}"
            )
            relationships.append(
                {
                    "type": effective_relation_type,
                    "from": {"label": "Position", "key": position_key},
                    "to": {"label": label, "key": key},
                    "properties": {
                        "status": properties.get("status", "待审核"),
                        "evidence_ids": properties.get("evidence_ids", []),
                    },
                }
            )

    return {
        "schema_version": "1.0",
        "nodes": nodes,
        "relationships": relationships,
        "source": "rag-job-definition",
    }
