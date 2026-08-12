from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


HUMAN_FIELDS = (
    "human_review_action",
    "human_final_decision",
    "human_target_existing_role_id",
    "human_target_existing_role_name",
    "human_review_note",
    "human_confidence",
    "reviewer_id",
    "reviewed_at",
)

SYSTEM_FIELDS = (
    "stable_candidate_id",
    "candidate_display_name",
    "discovery_rank",
    "discovery_score",
    "independent_support",
    "representative_jd_count",
    "representative_company_count",
    "quality_flags",
    "existing_role_coverage",
    "duty_closure_difference",
    "output_difference",
    "cross_company_boundary_repeat",
    "system_governance_recommendation",
    "target_existing_role_id",
    "target_existing_role_name",
    "system_reason",
    "system_rule_trace",
    "advocate_summary",
    "falsifier_summary",
    "auditor_summary",
    "supported_claim_count",
    "partial_claim_count",
    "unsupported_claim_count",
    "evidence_grounding_rate",
    "key_responsibility_patterns",
    "key_business_outputs",
    "key_scenarios",
    "key_evidence_ids",
    "system_review_status",
)

QUEUE_FIELDS = (*SYSTEM_FIELDS, *HUMAN_FIELDS)

ACTION_OPTIONS = ("CONFIRM", "MODIFY", "DEFER", "REJECT")
DECISION_OPTIONS = (
    "PROPOSE_NEW_POSITION",
    "UPDATE_EXISTING_POSITION",
    "DIRECTION_OR_VARIANT",
    "DEFER",
    "REJECT",
)
CONFIDENCE_OPTIONS = ("HIGH", "MEDIUM", "LOW")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def freeze_assets(root: Path, assets: Mapping[str, str]) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for name, relative in assets.items():
        path = root / relative
        if not path.is_file():
            raise FileNotFoundError(f"Missing frozen asset: {relative}")
        result[name] = {"path": relative.replace("\\", "/"), "sha256": file_sha256(path)}
    return result


def frozen_assets_from_phase6_1(root: Path) -> dict[str, str]:
    validation = read_json(
        root
        / "outputs"
        / "phase6_1_governance_rule_recalibration_v2"
        / "phase6_1_validation_report.json"
    )
    assets = {
        name: value["path"]
        for name, value in validation["frozen_assets_after"].items()
    }
    assets.update(
        {
            "phase6_1_rules_v2": "config/phase6_governance_rules_v2.json",
            "phase6_1_candidate_results": "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json",
            "phase6_1_comparison": "outputs/phase6_1_governance_rule_recalibration_v2/governance_v1_vs_v2_comparison.json",
            "phase6_1_main_rule_trace": "outputs/phase6_1_governance_rule_recalibration_v2/AIDD_governance_v2_rule_trace.json",
            "phase6_1_distribution": "outputs/phase6_1_governance_rule_recalibration_v2/decision_distribution.json",
            "phase6_1_over_creation": "outputs/phase6_1_governance_rule_recalibration_v2/over_creation_diagnostic.json",
            "phase6_1_validation": "outputs/phase6_1_governance_rule_recalibration_v2/phase6_1_validation_report.json",
            "phase6_1_cost": "outputs/phase6_1_governance_rule_recalibration_v2/cost_audit.json",
        }
    )
    return assets


def _format_patterns(patterns: Sequence[Mapping[str, Any]], *, limit: int = 3) -> str:
    values = []
    for pattern in list(patterns)[:limit]:
        name = pattern.get("summary") or pattern.get("pattern_name") or "UNKNOWN"
        jd_count = pattern.get("independent_jd_count", 0)
        company_count = pattern.get("company_count")
        suffix = f"{jd_count} JD"
        if company_count is not None:
            suffix += f" / {company_count} companies"
        values.append(f"{name} [{suffix}]")
    return "\n".join(values)


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _generic_key_evidence(bundle: Mapping[str, Any], limit: int = 8) -> list[str]:
    patterns = bundle.get("cross_jd_patterns") or {}
    values: list[str] = []
    for key, pattern_limit, evidence_limit in (
        ("repeated_responsibilities", 2, 2),
        ("repeated_outputs", 2, 1),
        ("repeated_scenarios", 1, 1),
    ):
        for pattern in list(patterns.get(key) or [])[:pattern_limit]:
            values.extend(list(pattern.get("evidence_ids") or [])[:evidence_limit])
    if not values:
        values.extend(
            str(item.get("evidence_id") or "")
            for item in list(bundle.get("evidence") or [])[:limit]
        )
    return _unique(values)[:limit]


def _main_case_key_evidence(bundle: Mapping[str, Any]) -> list[str]:
    evidence = list(bundle.get("evidence") or [])
    terms = (
        "药物研发",
        "口袋",
        "计算平台",
        "预训练",
        "医疗领域",
        "分子生成",
        "分子动力学",
    )
    selected: list[str] = []
    for term in terms:
        item = next(
            (
                row
                for row in evidence
                if term in str(row.get("evidence_text") or "")
                and row.get("evidence_type") in {"RESPONSIBILITY", "BUSINESS_OUTPUT", "SCENARIO"}
            ),
            None,
        )
        if item:
            selected.append(str(item["evidence_id"]))
    selected.extend(_generic_key_evidence(bundle, limit=10))
    return _unique(selected)[:12]


def _selected_main_outputs(profile: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    patterns = list(profile.get("business_outputs") or [])
    terms = ("计算平台", "预训练模型", "基于口袋", "适用于医疗", "AI辅助药物")
    selected: list[Mapping[str, Any]] = []
    for term in terms:
        pattern = next((row for row in patterns if term in str(row.get("summary") or "")), None)
        if pattern and pattern not in selected:
            selected.append(pattern)
    return selected


def _compact_rule_trace(result: Mapping[str, Any]) -> str:
    selected = result.get("selected_rule") or result.get("decision")
    evaluation = next(
        (
            row
            for row in result.get("rule_evaluations") or []
            if row.get("rule") == selected
        ),
        None,
    )
    checks = []
    if evaluation:
        checks = [
            f"{row['field']}={row['actual']}→{'PASS' if row['passed'] else 'FAIL'}"
            for row in evaluation.get("conditions") or []
        ]
    return f"selected_rule={selected}; " + "; ".join(checks)


def build_review_package_data(root: Path) -> dict[str, Any]:
    phase5_summary = read_json(
        root / "outputs/phase5_candidate_semantic_enrichment_v1/candidate_phase5_summary.json"
    )
    v1_results = {
        stable_id: read_json(
            root
            / "outputs/phase6_candidate_agent_governance_v1/candidates"
            / f"{stable_id}.json"
        )
        for stable_id in (row["stable_candidate_id"] for row in phase5_summary)
    }
    v2_results = read_json(
        root
        / "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json"
    )
    v2_by_id = {row["stable_candidate_id"]: row for row in v2_results}
    main_cases = [row for row in phase5_summary if row["sample_group"] == "main_case"]
    if len(main_cases) != 1:
        raise ValueError("Expected exactly one frozen main case")
    main_case_id = main_cases[0]["stable_candidate_id"]
    ordered_summary = sorted(
        phase5_summary,
        key=lambda row: (row["stable_candidate_id"] != main_case_id, row["frozen_candidate_rank"]),
    )
    main_profile = read_json(
        root
        / "outputs/phase5_5_existing_role_semantic_baseline_v1/AIDD_semantic_boundary_profile_v1.json"
    )
    main_comparison = read_json(
        root
        / "outputs/phase5_5_existing_role_semantic_baseline_v1/aidd_vs_algorithm_engineer_semantic_comparison.json"
    )
    main_historical = read_json(
        root
        / "outputs/phase5_5_existing_role_semantic_baseline_v1/algorithm_engineer_historical_jd_statistics.json"
    )

    queue_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    evidence_seen: set[str] = set()
    bundles: dict[str, dict[str, Any]] = {}
    for summary in ordered_summary:
        stable_id = summary["stable_candidate_id"]
        bundle = read_json(
            root
            / "outputs/phase5_candidate_semantic_enrichment_v1/candidates"
            / f"{stable_id}.json"
        )
        bundles[stable_id] = bundle
        v1 = v1_results[stable_id]
        v2 = v2_by_id[stable_id]
        alternative = v1["existing_position_falsifier"]["strongest_existing_role_alternative"]
        audit = v1["evidence_audit"]
        total_claims = int(audit["supported_count"]) + int(audit["partial_count"]) + int(
            audit["unsupported_count"]
        )
        patterns = bundle.get("cross_jd_patterns") or {}
        key_evidence_ids = (
            _main_case_key_evidence(bundle)
            if stable_id == main_case_id
            else _generic_key_evidence(bundle)
        )
        evidence_map = {
            str(item["evidence_id"]): item for item in bundle.get("evidence") or []
        }
        missing = [value for value in key_evidence_ids if value not in evidence_map]
        if missing:
            raise ValueError(f"Unresolvable key evidence for {stable_id}: {missing}")
        for evidence_id in key_evidence_ids:
            if evidence_id in evidence_seen:
                continue
            item = evidence_map[evidence_id]
            evidence_seen.add(evidence_id)
            evidence_rows.append(
                {
                    "evidence_id": evidence_id,
                    "candidate_id": stable_id,
                    "jd_id": str(item.get("jd_id") or ""),
                    "company": str(item.get("company") or ""),
                    "raw_job_title": str(item.get("raw_job_title") or ""),
                    "evidence_type": str(item.get("evidence_type") or ""),
                    "raw_evidence_span": str(item.get("evidence_text") or ""),
                    "duplicate_cluster": next(
                        (
                            str(row.get("duplicate_cluster_id") or "")
                            for row in bundle.get("selected_supporting_jds") or []
                            if row.get("jd_id") == item.get("jd_id")
                        ),
                        "",
                    ),
                    "source": str(item.get("source_name") or ""),
                }
            )

        if stable_id == main_case_id:
            responsibilities = _format_patterns(main_profile["responsibility_closures"], limit=4)
            outputs = _format_patterns(_selected_main_outputs(main_profile), limit=6)
            advocate_summary = (
                "支持新边界："
                + _format_patterns(main_profile["responsibility_closures"], limit=2).replace("\n", "；")
                + "；核心药物研发闭环在多家公司重复。"
            )
            coverage = main_comparison["coverage"]
            falsifier_summary = (
                f"最强替代岗位为算法工程师，2022历史独立支持"
                f"{main_historical['independent_jd_count']}条；职责闭环覆盖"
                f"{coverage['responsibility_closure_coverage']:.2%}，业务产出覆盖"
                f"{coverage['business_output_coverage']:.2%}，技能覆盖"
                f"{coverage['skill_coverage']:.2%}。算法工程师仍能解释部分通用模型、平台、算法和报告类产出。"
            )
            auditor_summary = (
                f"V1 Evidence Auditor：SUPPORTED {audit['supported_count']} / PARTIAL "
                f"{audit['partial_count']} / UNSUPPORTED {audit['unsupported_count']}；"
                "Phase 5.5细粒度claims均绑定原文证据。"
            )
        else:
            responsibilities = _format_patterns(patterns.get("repeated_responsibilities") or [])
            outputs = _format_patterns(patterns.get("repeated_outputs") or [])
            advocate_summary = str(v1["novelty_advocate"].get("strongest_argument") or "")
            falsifier_summary = str(v1["existing_position_falsifier"].get("strongest_argument") or "")
            auditor_summary = (
                f"SUPPORTED {audit['supported_count']} / PARTIAL {audit['partial_count']} / "
                f"UNSUPPORTED {audit['unsupported_count']}"
            )
        row = {
            "stable_candidate_id": stable_id,
            "candidate_display_name": bundle["tentative_name"],
            "discovery_rank": int(summary["frozen_candidate_rank"]),
            "discovery_score": float(summary["discovery_score"]),
            "independent_support": int(bundle["discovery_snapshot"]["independent_support"]),
            "representative_jd_count": int(summary["selected_jd_count"]),
            "representative_company_count": int(summary["independent_company_count"]),
            "quality_flags": "|".join(summary.get("quality_flags") or []),
            "existing_role_coverage": v2["input_dimensions"]["existing_role_coverage"],
            "duty_closure_difference": v2["input_dimensions"]["duty_closure_difference"],
            "output_difference": v2["input_dimensions"]["output_difference"],
            "cross_company_boundary_repeat": v2["input_dimensions"]["cross_company_boundary_repeat"],
            "system_governance_recommendation": v2["decision"],
            "target_existing_role_id": str(alternative.get("standard_job_id") or ""),
            "target_existing_role_name": str(alternative.get("standard_job_name") or ""),
            "system_reason": str(v2.get("precedence_reason") or ""),
            "system_rule_trace": _compact_rule_trace(v2),
            "advocate_summary": advocate_summary,
            "falsifier_summary": falsifier_summary,
            "auditor_summary": auditor_summary,
            "supported_claim_count": int(audit["supported_count"]),
            "partial_claim_count": int(audit["partial_count"]),
            "unsupported_claim_count": int(audit["unsupported_count"]),
            "evidence_grounding_rate": (
                round((int(audit["supported_count"]) + int(audit["partial_count"])) / total_claims, 6)
                if total_claims
                else 0.0
            ),
            "key_responsibility_patterns": responsibilities,
            "key_business_outputs": outputs,
            "key_scenarios": _format_patterns(patterns.get("repeated_scenarios") or []),
            "key_evidence_ids": "|".join(key_evidence_ids),
            "system_review_status": "PENDING_HUMAN_REVIEW",
            **{field: "" for field in HUMAN_FIELDS},
        }
        queue_rows.append(row)

    main_bundle = bundles[main_case_id]
    main_v1 = v1_results[main_case_id]
    main_v2 = v2_by_id[main_case_id]
    main_outputs = _selected_main_outputs(main_profile)
    main_case_detail = {
        "stable_candidate_id": main_case_id,
        "candidate_display_name": main_bundle["tentative_name"],
        "discovery": {
            "rank": main_bundle["discovery_snapshot"]["frozen_candidate_rank"],
            "score": main_bundle["discovery_snapshot"]["discovery_score"],
            "independent_support": main_bundle["discovery_snapshot"]["independent_support"],
        },
        "skills": [str(item.get("skill_name") or item.get("standard_name") or item.get("name") or "") for item in main_bundle["candidate_skills"]],
        "selected_jds": [
            {
                "jd_id": row["jd_id"],
                "company": row["company"],
                "raw_job_title": row["raw_job_title"],
            }
            for row in main_bundle["selected_supporting_jds"]
        ],
        "dimensions": dict(main_v2["input_dimensions"]),
        "responsibility_closures": list(main_profile["responsibility_closures"])[:6],
        "business_outputs": main_outputs,
        "scenarios": list((main_bundle.get("cross_jd_patterns") or {}).get("repeated_scenarios") or []),
        "comparison": {
            "strongest_existing_role_alternative": main_v1["existing_position_falsifier"]["strongest_existing_role_alternative"],
            "historical_independent_support": main_historical["independent_jd_count"],
            **main_comparison["coverage"],
            "interpretation": "算法工程师仍能解释部分通用模型、平台、算法和报告类产出，但对AIDD核心药物研发职责闭环覆盖较低。",
        },
        "advocate_summary": queue_rows[0]["advocate_summary"],
        "falsifier_summary": queue_rows[0]["falsifier_summary"],
        "auditor_summary": queue_rows[0]["auditor_summary"],
        "rule_trace": _compact_rule_trace(main_v2),
        "quality_risks": [
            {
                "flag": "SOURCE_CONCENTRATED",
                "explanation": "代表证据来自多家公司，但数据来源渠道集中，因此外部市场代表性仍需谨慎；这不是单企业支持。",
            }
        ],
        "representative_company_count": main_profile["sampling"]["selected_company_count"],
        "human_fields": {field: "" for field in HUMAN_FIELDS},
    }
    return {
        "schema_version": "phase6_2_human_review_queue_v1",
        "review_status": "WAITING_FOR_HUMAN_REVIEW",
        "queue_fields": list(QUEUE_FIELDS),
        "human_fields": list(HUMAN_FIELDS),
        "validation_options": {
            "human_review_action": list(ACTION_OPTIONS),
            "human_final_decision": list(DECISION_OPTIONS),
            "human_confidence": list(CONFIDENCE_OPTIONS),
        },
        "queue_rows": queue_rows,
        "evidence_rows": evidence_rows,
        "main_case": main_case_detail,
    }


def write_csv_queue(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=QUEUE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def review_instructions_markdown() -> str:
    return """# Phase 6.2 Human Review Instructions

## 审核任务

审核员需要判断系统治理建议是否应被真人确认，而不是重新运行算法。所有候选仍处于人工审核前状态，任何 `PROPOSE_NEW_POSITION` 都不等于正式标准岗位。

## 核心原则

- 技能组合新颖、高 Discovery Score、名称不同、行业修饰或工具框架变化，均不单独构成新岗位。
- 重点判断职责闭环是否形成稳定差异、业务产出是否形成实质差异、边界是否跨企业重复，以及已有岗位是否只能部分解释。
- 同时阅读 Advocate 支持理由、Falsifier 最强替代解释、Auditor 证据审计和 Quality Flags。

## human_review_action

- `CONFIRM`：接受系统建议；`human_final_decision` 可以留空。
- `MODIFY`：修改系统建议；必须填写 `human_final_decision`。
- `DEFER`：人工认为证据不足，后续结果解析为 DEFER。
- `REJECT`：人工拒绝候选进入岗位更新链，后续结果解析为 REJECT。

## 决策含义

- `PROPOSE_NEW_POSITION`：职责显著分化、产出存在实质差异、跨企业重复稳定且已有岗位不能完整吸收；仍只是等待后续治理的新岗位候选资产。
- `UPDATE_EXISTING_POSITION`：未形成独立岗位，但出现稳定重复的重要新能力结构。
- `DIRECTION_OR_VARIANT`：职责主要属于已有岗位，差异集中在技术、行业、工具或应用方向。
- `DEFER`：证据不足、边界有争议、字段不完整或需要继续观察。
- `REJECT`：主要是噪声、过度组合或被已有岗位完全解释，且没有保留价值。

## 目标岗位填写

若 `MODIFY` 到 UPDATE 或 DIRECTION，必须填写人工目标岗位 ID 和名称。若 `CONFIRM` 且系统已有目标岗位，可不重复填写。

## 停止条件

填写完成后保存并回传工作簿。在人工文件回传并通过验证前，Phase 7 严禁执行。
"""


def review_summary_markdown(data: Mapping[str, Any]) -> str:
    distribution = Counter(
        row["system_governance_recommendation"] for row in data["queue_rows"]
    )
    main = data["main_case"]
    return "\n".join(
        [
            "# Phase 6.2 Review Package Summary",
            "",
            "- Package status：`WAITING_FOR_HUMAN_REVIEW`",
            f"- Candidate count：{len(data['queue_rows'])}",
            f"- Decision distribution：{dict(distribution)}",
            "- Human fields：全部为空",
            "- External API / LLM：0",
            "- Phase 7：未执行",
            "",
            "## AIDD主案例",
            "",
            f"- Stable ID：`{main['stable_candidate_id']}`",
            f"- Discovery：rank {main['discovery']['rank']} / score {main['discovery']['score']} / independent support {main['discovery']['independent_support']}",
            f"- Representative：10 JD / {main['representative_company_count']} companies",
            f"- Dimensions：{main['dimensions']}",
            f"- System recommendation：`PROPOSE_NEW_POSITION`，仍为 `PENDING_HUMAN_REVIEW`",
            "- 支持证据与算法工程师反证均已写入主表和AIDD主案例sheet。",
        ]
    ) + "\n"
