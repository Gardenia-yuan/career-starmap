"""Deterministic, evidence-bound semantic signals for discovery candidates.

This side-effect-free adaptation of ``candidate-main-pipeline-v1@686350c``
returns only evidence identifiers and aggregate counts.  Raw JD text is read
transiently and is never persisted.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence


ACTION_TERMS = (
    "负责", "参与", "设计", "研发", "开发", "优化", "搭建", "实现", "推进",
    "建设", "研究", "分析", "交付", "产出", "支持", "制定", "构建", "训练",
    "部署", "维护", "评估", "测试", "预测", "识别", "解决", "管理", "主导",
)
REQUIREMENT_MARKERS = (
    "任职要求", "资格要求", "岗位要求", "职位要求", "任职资格", "应聘要求",
    "基本要求", "任职条件", "职位资格",
)
OUTPUT_TERMS = (
    "模型", "算法", "平台", "系统", "工具", "服务", "接口", "方案", "报告",
    "结果", "产品", "模块", "软件", "代码", "引擎", "框架", "数据集", "预测",
    "推荐", "识别", "交付", "产出", "候选", "化合物", "分子", "流程",
)


def evidence_ids(evidence_records: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return deterministic, unique evidence identifiers from current records."""

    return sorted({
        str(record.get("evidence_id"))
        for record in evidence_records
        if record.get("evidence_id") not in (None, "")
    })


def _evidence_text(record: Mapping[str, Any]) -> str:
    for field in ("evidence_text", "text", "raw_span"):
        if record.get(field):
            return str(record[field])
    return ""


def _is_duty_evidence(record: Mapping[str, Any]) -> bool:
    evidence_type = str(record.get("evidence_type") or "").casefold()
    if evidence_type in {"职责", "responsibility", "duty"}:
        return True
    text = _evidence_text(record)
    return bool(text) and any(term in text for term in ACTION_TERMS) and not any(
        marker in text for marker in REQUIREMENT_MARKERS
    )


def _is_output_evidence(record: Mapping[str, Any]) -> bool:
    return _is_duty_evidence(record) and any(
        term in _evidence_text(record) for term in OUTPUT_TERMS
    )


def build_candidate_semantic_trace(
    candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build an audit trace without changing discovery classification or rank."""

    valid_ids = evidence_ids(evidence_records)
    duty_ids = sorted(
        str(record["evidence_id"])
        for record in evidence_records
        if record.get("evidence_id") not in (None, "") and _is_duty_evidence(record)
    )
    output_ids = sorted(
        str(record["evidence_id"])
        for record in evidence_records
        if record.get("evidence_id") not in (None, "") and _is_output_evidence(record)
    )
    return {
        "algorithm": "phase5_rule_evidence_extractor",
        "source_ref": "686350c",
        "candidate_id": candidate.get("candidate_id"),
        "evidence_ids": valid_ids,
        "duty_evidence_ids": duty_ids,
        "output_evidence_ids": output_ids,
        "all_claims_evidence_bound": bool(valid_ids),
        "offline_deterministic": True,
    }
