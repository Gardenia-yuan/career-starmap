"""Convert main normalized records into KG records and import payloads."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .contracts import canonical_normalized_jd
from .lineage import LineageCrosswalk, stable_lineage_id


def normalized_jd_to_graph_record(record: Mapping[str, Any]) -> dict[str, Any]:
    canonical = canonical_normalized_jd(record)
    lineage = LineageCrosswalk.from_normalized(canonical)
    skill_details = canonical["skills"]
    skills = [item["standard_name"] for item in skill_details]
    return {
        "job_id": lineage.graph_job_key,
        "job_key": lineage.graph_job_key,
        "job_name": canonical["standard_job_name"],
        "raw_title": canonical["raw_job_title"],
        "company_name": canonical.get("company"),
        "city": canonical.get("city"),
        "district": canonical.get("district"),
        "min_salary": canonical.get("salary_min"),
        "max_salary": canonical.get("salary_max"),
        "job_desc": canonical["cleaned_description"],
        "skills": skills,
        "skill_details": skill_details,
        "responsibilities": canonical.get("responsibilities") or [],
        "scenarios": canonical.get("scenarios") or [],
        "edu_require": canonical.get("normalized_education"),
        "exp_require": canonical.get("normalized_experience"),
        "publish_year": canonical["year"],
        "recruit_num": canonical.get("recruitment_count"),
        "data_source": canonical.get("source_platform"),
        "source": canonical.get("source") or {},
        "standard_job_id": canonical.get("standard_job_id"),
        "job_family": canonical.get("job_family"),
        "dictionary_version": canonical["dictionary_version"],
        "extraction_confidence": canonical.get("extraction_confidence"),
        "lineage": lineage.to_dict(),
    }


def normalized_jd_to_graph_payload(record: Mapping[str, Any]) -> dict[str, Any]:
    graph_record = normalized_jd_to_graph_record(record)
    lineage = graph_record["lineage"]
    job_key = str(
        record.get("standard_job_id")
        or stable_lineage_id("job", graph_record.get("job_name"))
    )
    posting_key = str(graph_record["job_key"])
    evidence_key = str(lineage["evidence_id"])
    source = graph_record.get("source") or {}
    source_name = str(source.get("name") or graph_record.get("data_source") or "").strip()
    source_url = str(source.get("url") or "").strip()
    trace_properties = {
        "evidence_ids": [evidence_key],
        "source_name": source_name or None,
        "source_url": source_url or None,
        "published_at": source.get("published_at"),
    }
    nodes = [
        {
            "label": "Job",
            "key": job_key,
            "properties": {
                "name": graph_record.get("job_name"),
                "family": graph_record.get("job_family"),
                "dictionary_version": graph_record.get("dictionary_version"),
            },
        },
        {
            "label": "JobPosting",
            "key": posting_key,
            "properties": {
                "name": graph_record.get("raw_title"),
                "title": graph_record.get("raw_title"),
                "year": graph_record.get("publish_year"),
                "source": graph_record.get("data_source"),
                "confidence": graph_record.get("extraction_confidence"),
            },
        },
        {
            "label": "Evidence",
            "key": evidence_key,
            "properties": {
                "name": f"JD证据 · {evidence_key}",
                "normalized_jd_id": lineage["normalized_jd_id"],
                "raw_job_version_id": lineage["raw_job_version_id"],
                "source_content_hash": lineage["source_content_hash"],
            },
        },
    ]
    relationships = [
        {
            "type": "INSTANCE_OF",
            "from": {"label": "JobPosting", "key": posting_key},
            "to": {"label": "Job", "key": job_key},
            "properties": {},
        },
        {
            "type": "SUPPORTED_BY",
            "from": {"label": "JobPosting", "key": posting_key},
            "to": {"label": "Evidence", "key": evidence_key},
            "properties": {},
        },
    ]
    domain_name = str(graph_record.get("job_family") or "").strip()
    if domain_name:
        domain_key = stable_lineage_id("domain", domain_name)
        nodes.append(
            {
                "label": "Domain",
                "key": domain_key,
                "properties": {"name": domain_name},
            }
        )
        relationships.append(
            {
                "type": "BELONGS_TO",
                "from": {"label": "Job", "key": job_key},
                "to": {"label": "Domain", "key": domain_key},
                "properties": dict(trace_properties),
            }
        )
    if source_name:
        source_key = stable_lineage_id("source", source_name)
        nodes.append(
            {
                "label": "DataSource",
                "key": source_key,
                "properties": {
                    "name": source_name,
                    "source_type": source.get("type"),
                    "url": source_url or None,
                },
            }
        )
        relationships.append(
            {
                "type": "FROM_SOURCE",
                "from": {"label": "Evidence", "key": evidence_key},
                "to": {"label": "DataSource", "key": source_key},
                "properties": dict(trace_properties),
            }
        )
        relationships.append(
            {
                "type": "FROM_SOURCE",
                "from": {"label": "Job", "key": job_key},
                "to": {"label": "DataSource", "key": source_key},
                "properties": dict(trace_properties),
            }
        )
    for detail in graph_record["skill_details"]:
        skill = detail["standard_name"]
        category = str(detail.get("category") or "")
        if "框架" in category:
            entity_label = "Framework"
            relation_name = "USES_FRAMEWORK"
        elif "工具" in category:
            entity_label = "Tool"
            relation_name = "USES_TOOL"
        else:
            entity_label = "Skill"
            relation_name = "REQUIRES"
        skill_key = str(detail.get("skill_id") or stable_lineage_id(entity_label.lower(), skill))
        nodes.append(
            {
                "label": entity_label,
                "key": skill_key,
                "properties": {
                    "name": skill,
                    "category": detail.get("category"),
                    "technology_stack": detail.get("layer") or detail.get("category"),
                },
            }
        )
        relationships.append(
            {
                "type": f"CANDIDATE_{relation_name}" if detail.get("is_pending") else relation_name,
                "from": {"label": "Job", "key": job_key},
                "to": {"label": entity_label, "key": skill_key},
                "properties": {
                    **trace_properties,
                    "confidence": detail.get("confidence"),
                    "source_type": detail.get("source_type"),
                    "skill_level": detail.get("skill_level"),
                    "evidence": detail.get("evidence"),
                },
            }
        )
    for detail in graph_record["responsibilities"]:
        item_key = str(
            detail.get("id")
            or stable_lineage_id("responsibility", detail["standard_name"])
        )
        nodes.append(
            {
                "label": "Responsibility",
                "key": item_key,
                "properties": {
                    "name": detail["standard_name"],
                    "category": detail.get("category"),
                },
            }
        )
        relationships.append(
            {
                "type": "CANDIDATE_HAS_RESPONSIBILITY" if detail.get("is_pending") else "HAS_RESPONSIBILITY",
                "from": {"label": "Job", "key": job_key},
                "to": {"label": "Responsibility", "key": item_key},
                "properties": {
                    **trace_properties,
                    "confidence": detail.get("confidence"),
                    "evidence": detail.get("evidence"),
                },
            }
        )
    for detail in graph_record["scenarios"]:
        item_key = str(
            detail.get("id")
            or stable_lineage_id("scenario", detail["standard_name"])
        )
        nodes.append(
            {
                "label": "Scenario",
                "key": item_key,
                "properties": {
                    "name": detail["standard_name"],
                    "category": detail.get("category"),
                },
            }
        )
        relationships.append(
            {
                "type": "CANDIDATE_APPLIES_IN" if detail.get("is_pending") else "APPLIES_IN",
                "from": {"label": "Job", "key": job_key},
                "to": {"label": "Scenario", "key": item_key},
                "properties": {
                    **trace_properties,
                    "confidence": detail.get("confidence"),
                    "evidence": detail.get("evidence"),
                },
            }
        )
    return {
        "schema_version": "1.0",
        "nodes": nodes,
        "relationships": relationships,
        "lineage": lineage,
    }


def merge_graph_payloads(payloads: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    relationships: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    for payload in payloads:
        for node in payload.get("nodes") or []:
            key = (str(node["label"]), str(node["key"]))
            current = nodes.setdefault(key, dict(node))
            current.setdefault("properties", {}).update(node.get("properties") or {})
        for relation in payload.get("relationships") or []:
            source = relation["from"]
            target = relation["to"]
            key = (
                str(relation["type"]),
                str(source["label"]),
                str(source["key"]),
                str(target["label"]),
                str(target["key"]),
            )
            current = relationships.setdefault(key, dict(relation))
            current.setdefault("properties", {}).update(relation.get("properties") or {})
    return {
        "schema_version": "1.0",
        "nodes": list(nodes.values()),
        "relationships": list(relationships.values()),
    }


CHANGE_RELATION_TYPES = {
    "新增候选": "ABILITY_ADDED",
    "增强": "ABILITY_ENHANCED",
    "弱化": "ABILITY_WEAKENED",
    "删除候选": "ABILITY_REMOVED",
    "持续核心": "ABILITY_STABLE",
}


def ability_changes_to_graph_payload(
    changes: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Expose existing evolution results as temporal graph relationships."""

    nodes: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    for change in changes:
        position_name = str(change.get("standard_job_name") or "").strip()
        item_name = str(change.get("item_name") or "").strip()
        if not position_name or not item_name:
            continue
        position_key = str(
            change.get("standard_job_id") or stable_lineage_id("job", position_name)
        )
        item_label = "Skill" if change.get("item_type") == "技能" else "Responsibility"
        item_key = str(change.get("item_id") or stable_lineage_id(item_label.lower(), item_name))
        base_type = CHANGE_RELATION_TYPES.get(str(change.get("change_type") or ""))
        if base_type is None:
            continue
        approval_values = {"approved", "已批准", "已审核通过"}
        has_publication_gate = (
            "published" in change or "publication_review_status" in change
        )
        if has_publication_gate:
            approved = (
                change.get("published") is True
                and str(change.get("publication_review_status") or "").casefold()
                in approval_values
            )
        else:
            approved = (
                str(change.get("review_status") or "").casefold()
                in approval_values
            )
        relation_type = base_type if approved else f"CANDIDATE_{base_type}"
        nodes.extend(
            [
                {
                    "label": "Job",
                    "key": position_key,
                    "properties": {"name": position_name},
                },
                {
                    "label": item_label,
                    "key": item_key,
                    "properties": {
                        "name": item_name,
                        "category": change.get("category"),
                        "layer": change.get("parent_skill"),
                    },
                },
            ]
        )
        relationships.append(
            {
                "type": relation_type,
                "from": {"label": "Job", "key": position_key},
                "to": {"label": item_label, "key": item_key},
                "properties": {
                    "change_id": change.get("change_id"),
                    "target_year": change.get("target_year"),
                    "baseline_years": change.get("baseline_years") or [],
                    "baseline_frequency": change.get("baseline_frequency"),
                    "current_frequency": change.get("current_frequency"),
                    "change_strength": change.get("change_strength"),
                    "confidence": change.get("confidence"),
                    "partial_year": bool(change.get("partial_year")),
                    "review_status": change.get("review_status"),
                    "publication_review_status": change.get(
                        "publication_review_status"
                    ),
                    "published": change.get("published"),
                    "evidence_ids": change.get("representative_jd_ids") or [],
                    "change_evidence_ids": change.get("evidence_ids") or [],
                },
            }
        )
    return merge_graph_payloads(
        [{"schema_version": "1.0", "nodes": nodes, "relationships": relationships}]
    )
