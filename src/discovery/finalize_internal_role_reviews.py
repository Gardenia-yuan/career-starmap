#!/usr/bin/env python3
"""Finalize evidence-constrained internal reviews of potential new roles.

This stage deliberately makes no external request and never writes the formal
position dictionary.  It turns a small, versioned review configuration into a
strictly cited candidate definition and an explicit human approval queue.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Iterable

try:  # package import in tests
    from .apply_definition_collision_guardrail import normalize_name, position_aliases
    from .consolidate_role_definitions import consolidate
except ImportError:  # direct script execution
    from apply_definition_collision_guardrail import normalize_name, position_aliases
    from consolidate_role_definitions import consolidate


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POSITION_DICTIONARY = (
    ROOT
    / "data"
    / "dictionaries"
    / "versions"
    / "main_pipeline_candidate_v2"
    / "position"
    / "position_dictionary_v1_6_boundary_gold_aligned.json"
)
DEFAULT_REVIEW_CONFIG = ROOT / "config" / "new_job_internal_reviews_v1.json"

FIELD_SPECS = {
    "core_responsibilities": "responsibility",
    "required_skills": "skill",
    "bonus_skills": "skill",
    "typical_scenarios": "scenario",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def locate_discovery_file(directory: Path, required_key: str) -> Path:
    for path in sorted(directory.glob("*.json")):
        value = read_json(path)
        if isinstance(value, list) and value and isinstance(value[0], dict) and required_key in value[0]:
            return path
    raise FileNotFoundError(f"{directory} 中找不到包含 {required_key} 的 JSON 数组")


def cited_ids(review: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    for field in FIELD_SPECS:
        for item in review.get(field) or []:
            result.update(str(value) for value in item.get("evidence_ids") or [])
    return result


def validate_review(
    review: dict[str, Any],
    candidate: dict[str, Any],
    evidence_by_id: dict[str, dict[str, Any]],
) -> None:
    candidate_id = str(review.get("candidate_id") or "")
    actual_skills = set(str(value) for value in candidate.get("required_skills") or [])
    expected_skills = set(str(value) for value in review.get("expected_required_skills") or [])
    if expected_skills != actual_skills:
        raise ValueError(
            f"{candidate_id} 能力簇已漂移；期望 {sorted(expected_skills)}，实际 {sorted(actual_skills)}"
        )
    if not str(review.get("proposed_job_name") or "").strip():
        raise ValueError(f"{candidate_id} 缺少岗位名称")
    if not str(review.get("definition") or "").strip():
        raise ValueError(f"{candidate_id} 缺少岗位定义")
    for field, item_key in FIELD_SPECS.items():
        values = review.get(field) or []
        minimum = 1 if field == "bonus_skills" else 3
        if len(values) < minimum:
            raise ValueError(f"{candidate_id}.{field} 至少需要 {minimum} 项")
        for item in values:
            if not str(item.get(item_key) or "").strip():
                raise ValueError(f"{candidate_id}.{field} 存在空内容")
            references = {str(value) for value in item.get("evidence_ids") or []}
            if not references:
                raise ValueError(f"{candidate_id}.{field} 存在无证据条目")
            missing = references - set(evidence_by_id)
            if missing:
                raise ValueError(f"{candidate_id}.{field} 引用了不存在的证据：{sorted(missing)}")
            foreign = {
                evidence_id
                for evidence_id in references
                if str(evidence_by_id[evidence_id].get("candidate_id")) != candidate_id
            }
            if foreign:
                raise ValueError(f"{candidate_id}.{field} 引用了其他候选证据：{sorted(foreign)}")


def finalize_reviews(
    candidates: Iterable[dict[str, Any]],
    evidence: Iterable[dict[str, Any]],
    review_config: dict[str, Any],
    alias_index: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates_by_id = {str(row.get("candidate_id")): row for row in candidates}
    evidence_by_id = {str(row.get("evidence_id")): row for row in evidence}
    definitions: list[dict[str, Any]] = []
    collisions: list[dict[str, Any]] = []
    for review in review_config.get("reviews") or []:
        candidate_id = str(review.get("candidate_id") or "")
        candidate = candidates_by_id.get(candidate_id)
        if not candidate:
            raise ValueError(f"复核配置中的候选不存在：{candidate_id}")
        validate_review(review, candidate, evidence_by_id)
        proposed_name = str(review["proposed_job_name"]).strip()
        existing_job = alias_index.get(normalize_name(proposed_name))
        classification = "潜在独立岗位候选"
        review_status = "内部模型复核完成，待业务专家批准"
        if existing_job:
            classification = "既有岗位能力更新"
            review_status = "岗位名与既有字典碰撞，已自动降级为能力更新"
            collisions.append({
                "candidate_id": candidate_id,
                "proposed_job_name": proposed_name,
                "existing_standard_job": existing_job,
                "action": "downgraded_to_existing_job_update",
            })
        row = {
            "candidate_id": candidate_id,
            "source_classification": candidate.get("classification"),
            "classification": classification,
            "proposed_job_name": proposed_name,
            "aliases": list(review.get("aliases") or []),
            "definition": str(review["definition"]).strip(),
            **{field: list(review.get(field) or []) for field in FIELD_SPECS},
            "difference_from_existing_job": str(review.get("difference_from_existing_job") or "").strip(),
            "review_reason": str(review.get("review_reason") or "").strip(),
            "window_support": candidate.get("window_support"),
            "nearest_existing_job": candidate.get("nearest_existing_job"),
            "sim_final": candidate.get("sim_final"),
            "overall_score": candidate.get("overall_score"),
            "representative_jd_ids": candidate.get("representative_jd_ids") or [],
            "evidence_ids": sorted(cited_ids(review)),
            "evidence_validation_passed": True,
            "review_method": review_config.get("review_method"),
            "external_api_called": False,
            "formal_dictionary_write_allowed": False,
            "human_approval_required": True,
            "review_status": review_status,
        }
        definitions.append(row)
    return definitions, collisions


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                for key, value in row.items()
            })


def run_pipeline(
    discovery_dir: Path,
    output_dir: Path,
    review_config_path: Path,
    position_dictionary_path: Path,
) -> dict[str, Any]:
    candidate_path = locate_discovery_file(discovery_dir, "classification")
    evidence_path = locate_discovery_file(discovery_dir, "evidence_id")
    candidates = read_json(candidate_path)
    evidence = read_json(evidence_path)
    review_config = read_json(review_config_path)
    definitions, collisions = finalize_reviews(
        candidates,
        evidence,
        review_config,
        position_aliases(position_dictionary_path),
    )
    candidate_families, deduplication = consolidate([
        row for row in definitions if row["classification"] == "潜在独立岗位候选"
    ])
    selected_evidence_ids = {
        evidence_id for row in definitions for evidence_id in row["evidence_ids"]
    }
    selected_evidence = [
        row for row in evidence if str(row.get("evidence_id")) in selected_evidence_ids
    ]
    review_queue = [{
        "candidate_id": row["candidate_id"],
        "proposed_job_name": row["proposed_job_name"],
        "classification": row["classification"],
        "source_classification": row["source_classification"],
        "support_jd_count": (row.get("window_support") or {}).get("support_jd_count"),
        "support_company_count": (row.get("window_support") or {}).get("support_company_count"),
        "nearest_existing_job": row.get("nearest_existing_job"),
        "sim_final": row.get("sim_final"),
        "review_reason": row.get("review_reason"),
        "review_status": row.get("review_status"),
        "human_decision": "",
        "reviewer": "",
        "review_comment": "",
    } for row in definitions]

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "内部复核岗位定义.json", definitions)
    write_json(output_dir / "候选岗位族.json", candidate_families)
    write_json(output_dir / "岗位定义JD证据表.json", selected_evidence)
    write_json(output_dir / "岗位定义去重报告.json", deduplication)
    write_json(output_dir / "岗位名称碰撞报告.json", {
        "collision_count": len(collisions), "collisions": collisions,
    })
    write_csv(output_dir / "人工审核队列.csv", review_queue, [
        "candidate_id", "proposed_job_name", "classification", "source_classification",
        "support_jd_count", "support_company_count", "nearest_existing_job", "sim_final",
        "review_reason", "review_status", "human_decision", "reviewer", "review_comment",
    ])
    write_csv(output_dir / "岗位定义JD证据表.csv", selected_evidence, [
        "evidence_id", "candidate_id", "jd_id", "year", "raw_job_title", "evidence_type",
        "standard_item", "evidence_text", "extraction_confidence", "source_names", "source_urls",
        "source_version_id", "content_hash", "publish_time", "fetched_at",
    ])
    manifest = {
        "status": "complete",
        "stage": "evidence_constrained_internal_role_review",
        "input_candidate_file": str(candidate_path.resolve()),
        "input_evidence_file": str(evidence_path.resolve()),
        "review_config": str(review_config_path.resolve()),
        "position_dictionary": str(position_dictionary_path.resolve()),
        "definition_count": len(definitions),
        "potential_new_role_count": sum(row["classification"] == "潜在独立岗位候选" for row in definitions),
        "existing_update_count": sum(row["classification"] == "既有岗位能力更新" for row in definitions),
        "candidate_family_count": len(candidate_families),
        "evidence_count": len(selected_evidence),
        "collision_count": len(collisions),
        "external_api_called": False,
        "formal_dictionary_write_allowed": False,
        "human_approval_required": True,
    }
    write_json(output_dir / "运行元数据.json", manifest)
    (output_dir / "结果说明.md").write_text(
        "# 新岗位内部复核结果\n\n"
        f"- 完整岗位定义：{len(definitions)} 个\n"
        f"- 潜在独立岗位候选：{manifest['potential_new_role_count']} 个\n"
        f"- 既有岗位名称碰撞降级：{manifest['existing_update_count']} 个\n"
        f"- 已引用 JD 证据：{len(selected_evidence)} 条\n"
        "- 外部 API：未调用\n"
        "- 正式字典：未写入，必须完成人工审核队列后才可发布\n",
        encoding="utf-8",
    )
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="零外部API的新岗位证据约束内部复核")
    parser.add_argument("--discovery-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--review-config", default=str(DEFAULT_REVIEW_CONFIG))
    parser.add_argument("--position-dictionary", default=str(DEFAULT_POSITION_DICTIONARY))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_pipeline(
        Path(args.discovery_dir),
        Path(args.output_dir),
        Path(args.review_config),
        Path(args.position_dictionary),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
