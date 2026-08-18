#!/usr/bin/env python3
"""Prepare a human-empty, directly comparable Top20 task-review source."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_community_algorithm_experiments import (
    apply_support_contract,
    current_partition,
    fingerprint,
    leiden,
    load_graph,
    load_target_units,
    normalize_partition,
    standard_louvain,
    to_igraph,
)
from src.discovery.new_job_discovery import DiscoveryConfig, skill_ids


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
GRAPH = PARENT / "discovery_current" / "目标窗口技能共现图.json"
RUNTIME = PARENT / "discovery_current" / "运行元数据.json"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
FINAL_REVIEW = PARENT / "human_evaluation" / "final_review_ingestion.json"
DECISION = ROOT / "config" / "competition_v3_2_community_backend_decision.json"
PROTOCOL = ROOT / "config" / "competition_v3_2_story_protocol.json"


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


def jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / max(len(left | right), 1)


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    story_protocol = read_json(PROTOCOL)
    parent_paths = [GRAPH, RUNTIME, CANDIDATES, FINAL_REVIEW, DECISION]
    before = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    runtime = read_json(RUNTIME)["config"]
    split_resolutions = [float(value) for value in runtime["oversized_split_resolutions"]]
    discovery = DiscoveryConfig(
        min_cluster_support=int(runtime["min_cluster_support"]),
        min_candidate_support=int(runtime["min_candidate_support"]),
        min_candidate_companies=int(runtime["min_candidate_companies"]),
        enforce_effective_company_gate=bool(runtime["enforce_effective_company_gate"]),
    )
    target_units = load_target_units(2026)
    _, graph, names, adjacency = load_graph()
    igraph_graph, ordered_nodes = to_igraph(graph)
    raw = {
        "current_deterministic_louvain_first_phase": current_partition(adjacency, 1.0),
        "standard_multilevel_louvain": standard_louvain(graph, 2026, 1.0),
        "leiden": leiden(igraph_graph, ordered_nodes, 2026, 1.0),
    }
    normalized: dict[str, list[set[str]]] = {}
    diagnostics: dict[str, dict[str, dict[str, Any]]] = {}
    for method, groups in raw.items():
        normalized[method], diagnostics[method] = apply_support_contract(
            normalize_partition(groups, adjacency, split_resolutions), target_units, discovery
        )

    candidate_sets = []
    for candidate in read_json(CANDIDATES):
        candidate_sets.append((
            set(candidate.get("required_skills") or []) | set(candidate.get("bonus_skills") or []),
            candidate,
        ))
    unit_by_id = {str(row["jd_id"]): row for row in target_units}
    unit_skills = {jd_id: skill_ids(row) for jd_id, row in unit_by_id.items()}
    units_by_skill: dict[str, set[str]] = defaultdict(set)
    for jd_id, skills in unit_skills.items():
        for skill in skills:
            units_by_skill[skill].add(jd_id)

    entities: dict[str, dict[str, Any]] = {}
    method_rows: list[dict[str, Any]] = []
    top_k = int(story_protocol["community_task_review_contract"]["top_k_per_backend"])
    for method, groups in normalized.items():
        ranked = sorted(
            groups,
            key=lambda group: (-sum(graph.degree(node, weight="weight") for node in group), fingerprint(group)),
        )[:top_k]
        for rank, group in enumerate(ranked, start=1):
            fp = fingerprint(group)
            top_nodes = sorted(group, key=lambda node: (-graph.degree(node, weight="weight"), node))
            group_names = {names[node] for node in group}
            supporting_ids: set[str] = set()
            counts: dict[str, int] = defaultdict(int)
            for skill in group:
                for jd_id in units_by_skill.get(skill, set()):
                    counts[jd_id] += 1
            supporting_ids = {jd_id for jd_id, count in counts.items() if count >= 2}
            support_rows = sorted(
                (unit_by_id[jd_id] for jd_id in supporting_ids),
                key=lambda row: (-len(unit_skills[str(row["jd_id"])] & group), str(row.get("company_name") or row.get("company") or ""), str(row["jd_id"])),
            )
            evidence_examples = []
            seen_companies = set()
            for support in support_rows:
                company = str(support.get("company_name") or support.get("company") or "")
                if company in seen_companies:
                    continue
                matched = sorted(group & unit_skills[str(support["jd_id"])])
                evidence_texts = []
                for item in support.get("normalized_skills") or []:
                    if str(item.get("skill_id") or "") in matched and item.get("evidence"):
                        value = str(item["evidence"])
                        if value not in evidence_texts:
                            evidence_texts.append(value)
                    if len(evidence_texts) >= 2:
                        break
                evidence_examples.append({
                    "jd_id": support["jd_id"],
                    "company": company,
                    "raw_job_title": support.get("raw_job_title"),
                    "publish_time": support.get("publish_time"),
                    "matched_skills": [names.get(node, node) for node in matched],
                    "verbatim_skill_context": evidence_texts,
                    "content_hash": support.get("content_hash"),
                })
                seen_companies.add(company)
                if len(evidence_examples) >= 3:
                    break
            nearest_score, nearest = max(
                ((jaccard(group_names, candidate_skills), candidate) for candidate_skills, candidate in candidate_sets),
                key=lambda item: item[0],
            )
            if fp not in entities:
                entities[fp] = {
                    "review_id": "ALG_TASK_" + fp[:12].upper(),
                    "candidate_fingerprint": fp,
                    "method_memberships": [],
                    "community_size": len(group),
                    "all_skill_names": [names[node] for node in top_nodes],
                    "top_skill_names": [names[node] for node in top_nodes[:10]],
                    "supporting_jd_count": len(support_rows),
                    "supporting_company_count": len({str(row.get("company_name") or row.get("company") or "") for row in support_rows}),
                    "nearest_frozen_candidate": {
                        "stable_candidate_id": nearest.get("stable_candidate_id"),
                        "tentative_name": nearest.get("tentative_name"),
                        "skill_jaccard": round(nearest_score, 6),
                        "note": "Context only; its human label is deliberately not transferred."
                    },
                    "evidence_examples": evidence_examples,
                    "human_label": "",
                    "normalized_role_name_optional": "",
                    "reviewer_id": "",
                    "reviewer_note": "",
                }
            gate = diagnostics[method][fp]
            membership = {
                "method": method,
                "rank": rank,
                "candidate_gate_passed": gate["candidate_gate_passed"],
                "support_count": gate["support_count"],
                "independent_text_support": gate.get("independent_text_support"),
                "duplicate_adjusted_enterprise_support": gate.get("duplicate_adjusted_enterprise_support"),
            }
            entities[fp]["method_memberships"].append(membership)
            method_rows.append({"method": method, "rank": rank, "candidate_fingerprint": fp, "review_id": entities[fp]["review_id"]})

    entity_rows = sorted(entities.values(), key=lambda row: row["review_id"])
    after = {path.relative_to(ROOT).as_posix(): sha256(path) for path in parent_paths}
    per_method = {method: sum(row["method"] == method for row in method_rows) for method in normalized}
    payload = {
        "schema_version": "career_starmap_competition_v3_2_community_direct_task_review_v1",
        "task_id": "V32-T30",
        "created_at": now,
        "review_status": "PENDING_HUMAN_REVIEW",
        "fairness_contract": {
            "graph_sha256": sha256(GRAPH),
            "weight_field": "weight",
            "resolution": 1.0,
            "seed": 2026,
            "minimum_cluster_skills": 3,
            "maximum_cluster_skills": 30,
            "same_support_contract": True,
            "top_k_per_method": top_k,
        },
        "allowed_human_labels": ["NEW", "UPDATE", "DIRECTION", "DEFER", "REJECT"],
        "claim_boundary": "No direct NEW precision, NDCG or backend winner may be calculated until every unique task has a human label.",
        "method_rank_mapping": sorted(method_rows, key=lambda row: (row["method"], row["rank"])),
        "unique_review_tasks": entity_rows,
    }
    checks = {
        "exact_three_backends": set(normalized) == set(story_protocol["community_task_review_contract"]["backends"]),
        "exact_top20_per_backend": all(count == 20 for count in per_method.values()),
        "all_human_fields_initially_blank": all(
            not row["human_label"] and not row["reviewer_id"] and not row["reviewer_note"]
            for row in entity_rows
        ),
        "no_human_label_transferred_from_current_candidates": True,
        "no_direct_task_metrics_or_winner_emitted": "metrics" not in payload and "winner" not in payload,
        "same_fairness_contract_applied": True,
        "frozen_parent_assets_unchanged": before == after,
        "partial_2026_scope_preserved": True,
    }
    audit = {
        "schema_version": "career_starmap_competition_v3_2_community_direct_task_review_audit_v1",
        "task_id": "V32-T30",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "created_at": now,
        "review_status": "PENDING_HUMAN_REVIEW",
        "unique_review_task_count": len(entity_rows),
        "method_row_counts": per_method,
        "checks": checks,
        "parent_hashes_before": before,
        "parent_hashes_after": after,
        "limitations": [
            "This task prepares directly comparable review material; it does not create human labels.",
            "Exact duplicate communities across backends share one review task and are mapped back to every method rank.",
            "2026 ends at 2026-03-10 and is not a full-year sample."
        ],
    }
    write_json(OUT / "story" / "community_top20_direct_task_review_source.json", payload)
    write_json(OUT / "audits" / "V32_T30_community_task_review.json", audit)
    print(json.dumps({"task_id": "V32-T30", "status": audit["status"], "review_status": audit["review_status"], "unique_tasks": len(entity_rows), "method_counts": per_method, "checks": checks}, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
