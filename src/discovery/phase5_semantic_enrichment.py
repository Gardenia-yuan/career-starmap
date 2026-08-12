"""Phase 5 candidate semantic enrichment with raw-JD evidence binding.

This module consumes a frozen Phase 4 candidate table and cluster table.  It
does not discover, score, rank, classify, or govern candidates.  The local
extractor is deliberately conservative: a semantic observation is emitted
only when its evidence is an exact span of the raw JD.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence


PHASE5_SCHEMA_VERSION = "candidate_semantic_evidence_v1"
LOCAL_MODEL = "local_rule_evidence_extractor_v3_immutable_cache"
FORBIDDEN_GOVERNANCE_VALUES = {
    "PROPOSE_NEW_POSITION",
    "UPDATE_EXISTING_POSITION",
    "DIRECTION_OR_VARIANT",
    "DEFER",
    "REJECT",
}


def canonical_hash(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def frozen_candidate_index(
    candidate_rows: Sequence[Mapping[str, Any]],
    cluster_rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Join frozen candidates to clusters without recalculating rank or score."""
    clusters = {str(row["cluster_id"]): dict(row) for row in cluster_rows}
    result: dict[str, dict[str, Any]] = {}
    for frozen_rank, raw in enumerate(candidate_rows, start=1):
        row = dict(raw)
        stable_id = str(row.get("stable_candidate_id") or "")
        if not stable_id:
            raise ValueError("frozen candidate is missing stable_candidate_id")
        cluster_id = str(row.get("source_cluster_id") or "")
        if cluster_id not in clusters:
            raise ValueError(f"missing frozen cluster for {stable_id}: {cluster_id}")
        result[stable_id] = {
            "candidate": row,
            "cluster": clusters[cluster_id],
            "frozen_rank": frozen_rank,
            "candidate_record_sha256": canonical_hash(row),
        }
    return result


# Fixed high-value development cohort.  The labels describe sampling purpose,
# never a desired semantic or governance answer.
DEFAULT_COHORT: tuple[tuple[str, str, str], ...] = (
    ("CAND_2023_D7080B349414", "AIDD_main_case", "main_case"),
    ("CAND_2023_0C97BC960D5F", "boundary_control_sample", "existing_direction_control"),
    ("CAND_2023_533E2486D888", "boundary_control_sample", "existing_direction_control"),
    ("CAND_2023_2A2E6C59F35E", "boundary_control_sample", "existing_direction_control"),
    ("CAND_2023_9DAF812C0825", "boundary_control_sample", "existing_direction_control"),
    ("CAND_2023_6B781A40D611", "high_discovery_score", "ambiguous_control"),
    ("CAND_2023_2476302E071A", "high_discovery_score", "ambiguous_control"),
    ("CAND_2023_4C2E01827236", "high_discovery_score", "ambiguous_control"),
    ("CAND_2023_B29B2F6E5989", "high_discovery_score", "ambiguous_control"),
)


def select_phase5_cohort(
    index: Mapping[str, Mapping[str, Any]],
    cohort: Sequence[tuple[str, str, str]] = DEFAULT_COHORT,
) -> list[dict[str, Any]]:
    if not 5 <= len(cohort) <= 15:
        raise ValueError("Phase 5 cohort must contain 5--15 candidates")
    selected: list[dict[str, Any]] = []
    for stable_id, reason, group in cohort:
        if stable_id not in index:
            raise ValueError(f"cohort candidate not found in frozen input: {stable_id}")
        joined = index[stable_id]
        selected.append(
            {
                **joined,
                "selection": {
                    "selected_for_phase5": reason,
                    "sample_group": group,
                    "target_answer_provided": False,
                },
            }
        )
    return selected


def stream_jsonl_subset(path: Path, target_ids: set[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            jd_id = str(row.get("jd_id") or "")
            if jd_id in target_ids:
                found[jd_id] = row
                if len(found) == len(target_ids):
                    break
    return found


def load_duplicate_subset(path: Path, target_ids: set[str]) -> dict[str, dict[str, Any]]:
    return stream_jsonl_subset(path, target_ids)


def _skill_ids(row: Mapping[str, Any]) -> frozenset[str]:
    values = row.get("unique_skill_ids") or []
    return frozenset(str(value) for value in values if value)


def select_supporting_jds(
    support_jd_ids: Sequence[str],
    metadata: Mapping[str, Mapping[str, Any]],
    duplicate_map: Mapping[str, Mapping[str, Any]],
    candidate_skill_ids: Sequence[str],
    target_count: int = 10,
) -> list[dict[str, Any]]:
    """Greedy diversity sample that is independent of semantic conclusions."""
    if target_count < 1:
        raise ValueError("target_count must be positive")
    pool: list[dict[str, Any]] = []
    for jd_id in support_jd_ids:
        if jd_id not in metadata:
            continue
        row = metadata[jd_id]
        duplicate = duplicate_map.get(jd_id, {})
        if duplicate and not bool(duplicate.get("counts_as_independent_support", True)):
            continue
        cluster_id = str(
            duplicate.get("duplicate_cluster_id")
            or row.get("duplicate_cluster_id")
            or f"UNMAPPED_{jd_id}"
        )
        pool.append(
            {
                "jd_id": jd_id,
                "duplicate_cluster_id": cluster_id,
                "representative_jd_id": str(
                    duplicate.get("representative_jd_id") or jd_id
                ),
                "company": str(row.get("company") or row.get("company_name") or ""),
                "raw_job_title": str(row.get("raw_job_title") or ""),
                "skill_ids": sorted(_skill_ids(row)),
                "source_name": str(row.get("source_name") or ""),
            }
        )

    # Only one candidate from each independent duplicate cluster can enter the sample.
    by_cluster: dict[str, dict[str, Any]] = {}
    candidate_skills = set(str(value) for value in candidate_skill_ids)
    for item in pool:
        cluster_id = item["duplicate_cluster_id"]
        current = by_cluster.get(cluster_id)
        item_overlap = len(set(item["skill_ids"]) & candidate_skills)
        current_overlap = (
            len(set(current["skill_ids"]) & candidate_skills) if current else -1
        )
        if current is None or (-item_overlap, item["jd_id"]) < (
            -current_overlap,
            current["jd_id"],
        ):
            by_cluster[cluster_id] = item

    remaining = list(by_cluster.values())
    selected: list[dict[str, Any]] = []
    seen_companies: set[str] = set()
    seen_titles: set[str] = set()
    seen_combos: set[tuple[str, ...]] = set()
    covered_skills: set[str] = set()
    while remaining and len(selected) < target_count:
        scored: list[tuple[tuple[int, int, int, int, str], dict[str, Any]]] = []
        for item in remaining:
            combo = tuple(sorted(set(item["skill_ids"]) & candidate_skills))
            new_skills = len(set(combo) - covered_skills)
            score = (
                1 if item["company"] and item["company"] not in seen_companies else 0,
                1 if item["raw_job_title"] and item["raw_job_title"] not in seen_titles else 0,
                1 if combo and combo not in seen_combos else 0,
                new_skills,
                # Reverse lexicographic ordering is avoided below by negating numerics
                # and using jd_id as the deterministic final tie-break.
                item["jd_id"],
            )
            scored.append((score, item))
        scored.sort(key=lambda pair: (-pair[0][0], -pair[0][1], -pair[0][2], -pair[0][3], pair[0][4]))
        chosen = scored[0][1]
        selected.append(chosen)
        remaining.remove(chosen)
        if chosen["company"]:
            seen_companies.add(chosen["company"])
        if chosen["raw_job_title"]:
            seen_titles.add(chosen["raw_job_title"])
        combo = tuple(sorted(set(chosen["skill_ids"]) & candidate_skills))
        if combo:
            seen_combos.add(combo)
            covered_skills.update(combo)

    for order, item in enumerate(selected, start=1):
        item["selection_order"] = order
        item["selection_policy"] = (
            "duplicate_cluster_unique_then_company_title_skill_combo_diversity"
        )
        item["selected_for_semantic_outcome"] = False
    return selected


CLAUSE_BOUNDARY = re.compile(r"[。；;\n\r]+|(?=\s*\d{1,2}[、\.．）\)])")
QUALIFICATION_HEADERS = (
    "任职资格", "任职要求", "职位要求", "岗位要求", "任职条件", "岗位条件",
    "岗位资格", "招聘要求", "资格要求",
)
DUTY_HEADERS = (
    "工作职责", "岗位职责", "职位职责", "职责描述", "工作内容", "岗位描述",
    "职位描述", "岗位责任",
)
ACTION_TERMS = (
    "负责", "参与", "研发", "开发", "构建", "搭建", "设计", "优化", "训练",
    "分析", "实现", "交付", "输出", "提供", "支持", "维护", "部署", "研究",
    "推动", "制定", "解决", "服务", "完成", "建立", "验证", "评估", "协作", "把握",
)
REQUIREMENT_TERMS = (
    "熟悉", "掌握", "具备", "优先", "经验", "学历", "专业", "年以上", "要求",
    "能力", "善于", "了解", "精通", "具有",
)


def clause_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for boundary in CLAUSE_BOUNDARY.finditer(text):
        end = boundary.start()
        if end > cursor:
            raw = text[cursor:end]
            left = len(raw) - len(raw.lstrip())
            right = len(raw.rstrip())
            if right > left:
                spans.append((cursor + left, cursor + right, raw[left:right]))
        cursor = boundary.end()
    if cursor < len(text):
        raw = text[cursor:]
        left = len(raw) - len(raw.lstrip())
        right = len(raw.rstrip())
        if right > left:
            spans.append((cursor + left, cursor + right, raw[left:right]))
    return spans


def _first_header(text: str, headers: Sequence[str]) -> int | None:
    positions = [text.find(header) for header in headers if text.find(header) >= 0]
    return min(positions) if positions else None


def context_type(text: str, start: int) -> str:
    qualification = _first_header(text, QUALIFICATION_HEADERS)
    duty = _first_header(text, DUTY_HEADERS)
    if qualification is not None and start >= qualification:
        return "REQUIREMENT_CONTEXT"
    if duty is not None and start >= duty:
        return "RESPONSIBILITY_CONTEXT"
    if qualification is not None and start < qualification:
        return "RESPONSIBILITY_CONTEXT"
    return "OTHER_CONTEXT"


RESPONSIBILITY_PATTERNS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("药物研发算法设计与开发", ("药物研发", "AI制药", "新药研发", "AIDD"), ("算法", "模型")),
    ("分子生成与设计", ("分子生成", "分子设计", "小分子设计"), ACTION_TERMS),
    ("分子计算、模拟或筛选", ("分子动力学", "分子模拟", "分子对接", "虚拟筛选", "自由能计算"), ACTION_TERMS),
    ("蛋白质结构计算与研究", ("蛋白质结构", "蛋白结构", "结构生物"), ACTION_TERMS),
    ("AI或算法模型研发与优化", ("算法", "模型", "机器学习", "深度学习"), ("研发", "开发", "构建", "设计", "优化", "训练", "调优", "研究")),
    ("平台、系统或工具开发", ("平台", "系统", "工具", "服务"), ("研发", "开发", "构建", "搭建", "设计", "实现", "维护", "建设")),
    ("数据处理与分析", ("数据", "特征", "指标"), ("处理", "分析", "挖掘", "治理", "清洗", "整合", "建模")),
    ("方案设计与业务支持", ("方案", "业务", "项目", "客户"), ("设计", "制定", "提供", "支持", "服务", "解决", "交付")),
    ("部署、运维与稳定性保障", ("部署", "运维", "稳定性", "故障", "集群", "容器"), ("负责", "实施", "保障", "维护", "优化", "解决", "建设")),
    ("研究预研与技术验证", ("技术", "研究", "趋势", "方法"), ("研究", "调研", "跟踪", "验证", "评估", "探索")),
    ("跨团队或项目协作", ("团队", "同事", "部门", "项目"), ("协作", "合作", "配合", "推动", "支持")),
    ("教学、培训或课程实施", ("教学", "课程", "培训", "学生"), ("负责", "设计", "开发", "授课", "指导", "实施")),
)

SCENARIO_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("药物研发或新药发现", ("药物研发", "新药研发", "新药发现", "AI制药")),
    ("虚拟筛选", ("虚拟筛选",)),
    ("分子生成与设计", ("分子生成", "分子设计", "小分子设计")),
    ("分子模拟与计算", ("分子模拟", "分子动力学", "分子对接", "自由能计算")),
    ("蛋白质结构研究", ("蛋白质结构", "蛋白结构预测", "结构生物")),
    ("推荐与个性化", ("推荐系统", "推荐场景", "个性化推荐")),
    ("自然语言处理", ("自然语言处理", "文本理解", "语义分析", "智能问答")),
    ("生成式内容生产", ("AI绘画", "图像生成", "文生图", "内容生成")),
    ("云平台与基础设施", ("云平台", "云计算", "基础设施", "容器平台")),
    ("数据平台与分析", ("数据平台", "数据分析", "大数据平台")),
    ("教育与创客实践", ("创客", "少儿编程", "机器人教育", "课程教学")),
    ("安全与隐私保护", ("隐私计算", "数据安全", "联邦学习", "密码学")),
)

OUTPUT_PATTERNS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("候选分子或先导化合物", ("候选分子", "先导化合物"), ("生成", "发现", "筛选", "设计", "获得", "输出")),
    ("筛选结果", ("筛选结果", "筛选报告"), ("输出", "提供", "生成", "获得", "完成", "交付")),
    ("计算或预测结果", ("计算结果", "预测结果"), ("输出", "提供", "生成", "获得", "完成", "交付", "实现")),
    ("算法或模型", ("算法", "模型"), ("开发", "研发", "构建", "设计", "训练", "优化", "调优", "交付", "实现")),
    ("平台", ("平台",), ("开发", "研发", "构建", "搭建", "建设", "交付", "实现")),
    ("工程系统或服务", ("系统", "服务"), ("开发", "研发", "构建", "搭建", "建设", "交付", "实现", "提供")),
    ("数据产品或数据集", ("数据产品", "数据集", "数据库", "知识库"), ("开发", "构建", "建设", "交付", "输出", "形成", "维护")),
    ("技术或业务方案", ("方案",), ("设计", "制定", "输出", "提供", "交付", "形成", "给出")),
    ("报告", ("报告",), ("输出", "撰写", "提供", "交付", "形成", "完成")),
    ("决策支持", ("决策支持", "决策依据"), ("提供", "形成", "输出", "支持")),
    ("课程或培训内容", ("课程", "培训内容", "教案"), ("开发", "设计", "制作", "交付", "输出", "完成")),
)


def _contains_any(text: str, terms: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(term.lower() in lowered for term in terms)


def is_explicit_duty_clause(clause: str) -> bool:
    """Require a duty-form verb, not merely a term somewhere in a requirement."""
    value = clause.strip()
    had_duty_header = False
    for header in DUTY_HEADERS:
        if value.startswith(header):
            value = value[len(header):].lstrip("：: ")
            had_duty_header = True
            break
    value = re.sub(r"^[\s·•*（(]*\d{0,2}[、\.．）)]*\s*", "", value)
    if re.match(r"^(熟悉|掌握|具备|具有|了解|精通|优先|要求|有\S{0,12}经验)", value):
        return False
    if had_duty_header:
        return True
    return any(value.startswith(term) for term in ACTION_TERMS)


def _make_evidence(
    jd: Mapping[str, Any], kind: str, start: int, end: int, evidence_id: str
) -> dict[str, Any]:
    text = str(jd.get("jd_text") or "")
    return {
        "evidence_id": evidence_id,
        "evidence_type": kind,
        "jd_id": str(jd.get("jd_id") or ""),
        "raw_job_title": str(jd.get("raw_job_title") or ""),
        "company": str(jd.get("company") or jd.get("company_name") or ""),
        "source_name": str(jd.get("source_name") or ""),
        "source_version_id": str(jd.get("source_version_id") or ""),
        "content_hash": str(jd.get("content_hash") or ""),
        "raw_jd_reference": {
            "source_name": str(jd.get("source_name") or ""),
            "source_raw_job_id": str(jd.get("source_raw_job_id") or ""),
            "source_version_id": str(jd.get("source_version_id") or ""),
        },
        "evidence_text": text[start:end],
        "evidence_span": {"start": start, "end": end},
    }


def extract_semantic_payload(
    jd: Mapping[str, Any],
    candidate_skills: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    text = str(jd.get("jd_text") or "")
    jd_id = str(jd.get("jd_id") or "")
    evidence: list[dict[str, Any]] = []
    responsibilities: list[dict[str, Any]] = []
    scenarios: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    skill_contexts: list[dict[str, Any]] = []
    counters: Counter[str] = Counter()

    def add_evidence(kind: str, start: int, end: int) -> str:
        counters[kind] += 1
        evidence_id = f"P5_{jd_id}_{kind[:3]}_{counters[kind]:02d}"
        evidence.append(_make_evidence(jd, kind, start, end, evidence_id))
        return evidence_id

    spans = clause_spans(text)
    for start, end, clause in spans:
        section = context_type(text, start)
        explicit_action = _contains_any(clause, ACTION_TERMS)
        explicit_duty = is_explicit_duty_clause(clause)
        if section == "RESPONSIBILITY_CONTEXT" and explicit_action and explicit_duty:
            for normalized_name, objects, actions in RESPONSIBILITY_PATTERNS:
                if _contains_any(clause, objects) and _contains_any(clause, actions):
                    evidence_id = add_evidence("RESPONSIBILITY", start, end)
                    responsibilities.append(
                        {
                            "responsibility_id": f"RSP_{canonical_hash([jd_id, normalized_name, start])[:12].upper()}",
                            "normalized_name": normalized_name,
                            "claim": clause,
                            "evidence_ids": [evidence_id],
                            "evidence_text": clause,
                            "evidence_span": {"start": start, "end": end},
                            "confidence": 0.9,
                            "extraction_method": LOCAL_MODEL,
                        }
                    )
            for scenario_name, terms in SCENARIO_PATTERNS:
                if _contains_any(clause, terms):
                    evidence_id = add_evidence("SCENARIO", start, end)
                    scenarios.append(
                        {
                            "scenario_id": f"SCN_{canonical_hash([jd_id, scenario_name, start])[:12].upper()}",
                            "scenario_name": scenario_name,
                            "claim": clause,
                            "evidence_ids": [evidence_id],
                            "confidence": 0.9,
                            "extraction_method": LOCAL_MODEL,
                        }
                    )
            for output_name, objects, actions in OUTPUT_PATTERNS:
                if _contains_any(clause, objects) and _contains_any(clause, actions):
                    evidence_id = add_evidence("BUSINESS_OUTPUT", start, end)
                    outputs.append(
                        {
                            "business_output_id": f"OUT_{canonical_hash([jd_id, output_name, start])[:12].upper()}",
                            "output_name": output_name,
                            "claim": clause,
                            "evidence_ids": [evidence_id],
                            "confidence": 0.9,
                            "extraction_method": LOCAL_MODEL,
                        }
                    )

    # Skill contexts are kept in their own evidence class and never promoted to
    # duty evidence.  Match raw mentions found by the frozen extraction where
    # possible, then bind the exact occurrence in the JD.
    normalized = jd.get("normalized_skills") or []
    mentions_by_standard: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for item in normalized:
        standard = str(item.get("standard_name") or "")
        raw = str(item.get("raw_skill") or standard)
        skill_id = str(item.get("skill_id") or "")
        if standard:
            mentions_by_standard[standard.lower()].append((raw, skill_id))
    for skill in candidate_skills:
        skill_name = str(skill.get("skill_name") or "")
        fallback_id = str(skill.get("skill_id") or "")
        candidates = mentions_by_standard.get(skill_name.lower(), [])
        if not candidates:
            candidates = [(skill_name, fallback_id)]
        matched = False
        for raw_name, skill_id in candidates:
            if not raw_name:
                continue
            match = re.search(re.escape(raw_name), text, flags=re.IGNORECASE)
            if not match:
                continue
            clause = next(
                (
                    (s, e, value)
                    for s, e, value in spans
                    if s <= match.start() < e
                ),
                (match.start(), match.end(), text[match.start():match.end()]),
            )
            start, end, context = clause
            evidence_id = add_evidence("SKILL_CONTEXT", start, end)
            skill_contexts.append(
                {
                    "skill_id": skill_id or fallback_id,
                    "skill_name": skill_name,
                    "context": context,
                    "context_type": context_type(text, match.start()),
                    "evidence_ids": [evidence_id],
                    "confidence": 1.0,
                    "extraction_method": "exact_raw_span_match",
                }
            )
            matched = True
            break
        if not matched:
            continue

    payload = {
        "schema_version": PHASE5_SCHEMA_VERSION,
        "jd_id": jd_id,
        "responsibilities": responsibilities,
        "scenarios": scenarios,
        "business_outputs": outputs,
        "skill_contexts": skill_contexts,
        "evidence": evidence,
    }
    validate_semantic_extraction_payload(payload, text)
    return payload


def validate_semantic_extraction_payload(payload: Mapping[str, Any], jd_text: str) -> None:
    required_arrays = (
        "responsibilities", "scenarios", "business_outputs", "skill_contexts", "evidence"
    )
    for key in required_arrays:
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Phase 5 schema field must be an array: {key}")
    evidence_by_id: dict[str, Mapping[str, Any]] = {}
    for item in payload["evidence"]:
        evidence_id = str(item.get("evidence_id") or "")
        if not evidence_id or evidence_id in evidence_by_id:
            raise ValueError("evidence_id must be present and unique")
        span = item.get("evidence_span") or {}
        start, end = span.get("start"), span.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(jd_text):
            raise ValueError(f"invalid evidence span: {evidence_id}")
        if jd_text[start:end] != item.get("evidence_text"):
            raise ValueError(f"evidence text is not an exact raw-JD span: {evidence_id}")
        evidence_by_id[evidence_id] = item

    rules = (
        ("responsibilities", "claim", "RESPONSIBILITY"),
        ("scenarios", "claim", "SCENARIO"),
        ("business_outputs", "claim", "BUSINESS_OUTPUT"),
        ("skill_contexts", "context", "SKILL_CONTEXT"),
    )
    for collection, claim_field, expected_type in rules:
        for item in payload[collection]:
            if not str(item.get(claim_field) or "").strip():
                raise ValueError(f"{collection} claim requires non-empty text")
            evidence_ids = item.get("evidence_ids")
            if not isinstance(evidence_ids, list) or not evidence_ids:
                raise ValueError(f"{collection} claim requires evidence_ids")
            for evidence_id in evidence_ids:
                evidence_item = evidence_by_id.get(str(evidence_id))
                if evidence_item is None:
                    raise ValueError(f"unknown evidence_id: {evidence_id}")
                if evidence_item.get("evidence_type") != expected_type:
                    raise ValueError(
                        f"{collection} cannot use {evidence_item.get('evidence_type')} evidence"
                    )


class SemanticTaskCache:
    """Small deterministic JSON cache used before any callable is invoked."""

    def __init__(self, path: Path):
        self.path = path
        self._items: dict[str, Any] = {}
        if path.exists():
            raw = load_json(path)
            if isinstance(raw, dict):
                self._items = raw

    def get_or_run(
        self,
        key: str,
        runner: Callable[[], Any],
        validator: Callable[[Any], None] | None = None,
    ) -> tuple[Any, bool]:
        if key in self._items:
            value = copy.deepcopy(self._items[key])
            if validator:
                validator(value)
            return value, True
        value = runner()
        if validator:
            validator(value)
        self._items[key] = copy.deepcopy(value)
        write_json(self.path, self._items)
        return copy.deepcopy(value), False


@dataclass
class CostAudit:
    model: str = LOCAL_MODEL
    task_count: int = 0
    api_call_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    retry_count: int = 0
    cache_hits: int = 0
    estimated_cost: float = 0.0
    actual_cost: float = 0.0
    paid_external_api_used: bool = False
    pricing_basis: str = "local deterministic extraction; no token billing"

    def record(self, jd_text: str, payload: Mapping[str, Any], cache_hit: bool) -> None:
        self.task_count += 1
        self.input_tokens += max(1, len(jd_text) // 4)
        self.output_tokens += max(
            1, len(json.dumps(payload, ensure_ascii=False)) // 4
        )
        if cache_hit:
            self.cache_hits += 1

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def candidate_skill_records(
    candidate: Mapping[str, Any],
    cluster: Mapping[str, Any],
    raw_jds: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    names = list(candidate.get("required_skills") or []) + list(
        candidate.get("bonus_skills") or []
    )
    allowed_ids = {str(value) for value in cluster.get("skills") or []}
    observed: dict[str, Counter[str]] = defaultdict(Counter)
    for jd in raw_jds:
        for item in jd.get("normalized_skills") or []:
            name = str(item.get("standard_name") or "").lower()
            skill_id = str(item.get("skill_id") or "")
            if name and skill_id and (not allowed_ids or skill_id in allowed_ids):
                observed[name][skill_id] += 1
    result: list[dict[str, str]] = []
    for name in names:
        matched = observed.get(str(name).lower())
        skill_id = matched.most_common(1)[0][0] if matched else ""
        result.append(
            {
                "skill_id": skill_id,
                "skill_name": str(name),
            }
        )
    return result


def build_discovery_snapshot(
    candidate: Mapping[str, Any], frozen_rank: int, record_hash: str
) -> dict[str, Any]:
    unified = dict(candidate.get("unified_v2") or {})
    window = dict(candidate.get("window_support") or {})
    diagnostics = dict(candidate.get("score_diagnostics") or {})
    return {
        "frozen_candidate_rank": frozen_rank,
        "discovery_score": candidate.get("overall_score"),
        "score_version": candidate.get("score_version"),
        "dimensions": {
            key: unified.get(key)
            for key in (
                "demand", "emergence", "cohesion", "skill_novelty", "market_diffusion"
            )
        },
        "quality_flags": list(candidate.get("quality_flags") or []),
        "independent_support": window.get("support_jd_count"),
        "effective_company_support": diagnostics.get("effective_company_support"),
        "source_cluster_id": candidate.get("source_cluster_id"),
        "cluster_method": candidate.get("cluster_method"),
        "target_year": candidate.get("target_window"),
        "frozen_candidate_record_sha256": record_hash,
    }


def _aggregate_patterns(
    observations: Sequence[Mapping[str, Any]], name_field: str
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for item in observations:
        name = str(item.get(name_field) or "")
        if not name:
            continue
        target = grouped.setdefault(
            name,
            {"pattern_name": name, "jd_ids": set(), "evidence_ids": [], "claim_count": 0},
        )
        target["claim_count"] += 1
        target["evidence_ids"].extend(str(x) for x in item.get("evidence_ids") or [])
        jd_id = str(item.get("jd_id") or "")
        if jd_id:
            target["jd_ids"].add(jd_id)
    result = []
    for value in grouped.values():
        if len(value["jd_ids"]) < 2:
            continue
        result.append(
            {
                "pattern_name": value["pattern_name"],
                "independent_jd_count": len(value["jd_ids"]),
                "jd_ids": sorted(value["jd_ids"]),
                "evidence_ids": sorted(set(value["evidence_ids"])),
                "claim_count": value["claim_count"],
            }
        )
    return sorted(result, key=lambda x: (-x["independent_jd_count"], x["pattern_name"]))


def build_candidate_bundle(
    selected: Mapping[str, Any],
    selected_jds: Sequence[Mapping[str, Any]],
    raw_jds: Mapping[str, Mapping[str, Any]],
    duplicate_map: Mapping[str, Mapping[str, Any]],
    cache: SemanticTaskCache,
    cost: CostAudit,
) -> dict[str, Any]:
    candidate = selected["candidate"]
    cluster = selected["cluster"]
    skills = candidate_skill_records(candidate, cluster, raw_jds.values())
    all_responsibilities: list[dict[str, Any]] = []
    all_scenarios: list[dict[str, Any]] = []
    all_outputs: list[dict[str, Any]] = []
    all_skill_contexts: list[dict[str, Any]] = []
    all_evidence: list[dict[str, Any]] = []
    supporting: list[dict[str, Any]] = []

    for selected_jd in selected_jds:
        jd_id = selected_jd["jd_id"]
        jd = raw_jds.get(jd_id)
        if jd is None:
            raise ValueError(f"raw JD not recovered: {jd_id}")
        text = str(jd.get("jd_text") or "")
        key = canonical_hash(
            {
                "schema": PHASE5_SCHEMA_VERSION,
                "model": LOCAL_MODEL,
                "candidate": candidate["stable_candidate_id"],
                "jd_id": jd_id,
                "content_hash": jd.get("content_hash"),
                "skills": skills,
            }
        )
        payload, hit = cache.get_or_run(
            key,
            lambda jd=jd: extract_semantic_payload(jd, skills),
            lambda value, text=text: validate_semantic_extraction_payload(value, text),
        )
        cost.record(text, payload, hit)
        for collection in (
            payload["responsibilities"], payload["scenarios"],
            payload["business_outputs"], payload["skill_contexts"],
        ):
            for item in collection:
                item["jd_id"] = jd_id
        all_responsibilities.extend(payload["responsibilities"])
        all_scenarios.extend(payload["scenarios"])
        all_outputs.extend(payload["business_outputs"])
        all_skill_contexts.extend(payload["skill_contexts"])
        for item in payload["evidence"]:
            item["duplicate_cluster_id"] = selected_jd["duplicate_cluster_id"]
        all_evidence.extend(payload["evidence"])
        supporting.append(
            {
                **selected_jd,
                "raw_evidence_view": {
                    "source_name": jd.get("source_name"),
                    "source_raw_job_id": jd.get("source_raw_job_id"),
                    "source_version_id": jd.get("source_version_id"),
                    "content_hash": jd.get("content_hash"),
                    "jd_text": text,
                },
                "semantic_counts": {
                    "responsibilities": len(payload["responsibilities"]),
                    "scenarios": len(payload["scenarios"]),
                    "business_outputs": len(payload["business_outputs"]),
                    "skill_contexts": len(payload["skill_contexts"]),
                },
            }
        )

    repeated_responsibilities = _aggregate_patterns(
        all_responsibilities, "normalized_name"
    )
    repeated_outputs = _aggregate_patterns(all_outputs, "output_name")
    repeated_scenarios = _aggregate_patterns(all_scenarios, "scenario_name")
    companies = {str(item.get("company") or "") for item in selected_jds}
    companies.discard("")
    duplicate_clusters = [item["duplicate_cluster_id"] for item in selected_jds]
    duplicate_risk = []
    if len(duplicate_clusters) != len(set(duplicate_clusters)):
        duplicate_risk.append("DUPLICATE_CLUSTER_REPEATED_IN_SELECTED_SAMPLE")
    missing = []
    for key, values in (
        ("responsibilities", all_responsibilities),
        ("scenarios", all_scenarios),
        ("business_outputs", all_outputs),
        ("skill_contexts", all_skill_contexts),
    ):
        if not values:
            missing.append(key)
    claim_count = sum(
        len(values)
        for values in (all_responsibilities, all_scenarios, all_outputs, all_skill_contexts)
    )
    evidenced_claim_count = sum(
        1
        for values in (all_responsibilities, all_scenarios, all_outputs, all_skill_contexts)
        for item in values
        if item.get("evidence_ids")
    )
    jds_with_semantics = sum(
        1 for item in supporting if sum(item["semantic_counts"].values()) > 0
    )
    status = (
        "READY_FOR_GOVERNANCE"
        if not duplicate_risk and claim_count and evidenced_claim_count == claim_count
        else "PARTIAL_EVIDENCE"
    )
    bundle = {
        "schema_version": PHASE5_SCHEMA_VERSION,
        "candidate_id": candidate.get("candidate_id"),
        "stable_candidate_id": candidate.get("stable_candidate_id"),
        "target_year": candidate.get("target_window"),
        "tentative_name": candidate.get("tentative_name"),
        "selection": selected["selection"],
        "discovery_snapshot": build_discovery_snapshot(
            candidate, selected["frozen_rank"], selected["candidate_record_sha256"]
        ),
        "candidate_skills": skills,
        "selected_supporting_jds": supporting,
        "responsibilities": all_responsibilities,
        "scenarios": all_scenarios,
        "business_outputs": all_outputs,
        "skill_contexts": all_skill_contexts,
        "cross_jd_patterns": {
            "repeated_responsibilities": repeated_responsibilities,
            "repeated_outputs": repeated_outputs,
            "repeated_scenarios": repeated_scenarios,
        },
        "evidence": all_evidence,
        "evidence_quality": {
            "raw_support_jd_count": len(cluster.get("support_jd_ids") or []),
            "selected_raw_jd_count": len(selected_jds),
            "independent_jd_count": len(set(duplicate_clusters)),
            "company_count": len(companies),
            "source_distribution": dict(
                Counter(str(item.get("source_name") or "") for item in selected_jds)
            ),
            "duplicate_risk": duplicate_risk,
            "missing_evidence_fields": missing,
            "claim_count": claim_count,
            "evidenced_claim_count": evidenced_claim_count,
            "claim_evidence_coverage": (
                round(evidenced_claim_count / claim_count, 6) if claim_count else 0.0
            ),
            "jd_semantic_coverage": round(jds_with_semantics / len(supporting), 6)
            if supporting else 0.0,
            "frozen_quality_flags_preserved": list(candidate.get("quality_flags") or []),
        },
        "phase5_status": status,
        "governance_decision": None,
        "formal_dictionary_write": False,
    }
    validate_candidate_bundle(bundle)
    return bundle


def validate_candidate_bundle(bundle: Mapping[str, Any]) -> None:
    if not str(bundle.get("stable_candidate_id") or "").startswith("CAND_"):
        raise ValueError("bundle must use stable_candidate_id as primary identity")
    evidence_ids = {
        str(item.get("evidence_id")) for item in bundle.get("evidence") or []
    }
    for collection in ("responsibilities", "scenarios", "business_outputs", "skill_contexts"):
        for claim in bundle.get(collection) or []:
            refs = claim.get("evidence_ids") or []
            if not refs or not set(str(value) for value in refs) <= evidence_ids:
                raise ValueError(f"unbound candidate claim in {collection}")
    serialized = json.dumps(bundle, ensure_ascii=False)
    if any(value in serialized for value in FORBIDDEN_GOVERNANCE_VALUES):
        raise ValueError("Phase 5 bundle contains a governance decision")
    if bundle.get("formal_dictionary_write") is not False:
        raise ValueError("Phase 5 cannot write a formal dictionary")


def summarize_bundle(bundle: Mapping[str, Any]) -> dict[str, Any]:
    quality = bundle["evidence_quality"]
    patterns = bundle["cross_jd_patterns"]
    snapshot = bundle["discovery_snapshot"]
    return {
        "candidate_id": bundle["candidate_id"],
        "stable_candidate_id": bundle["stable_candidate_id"],
        "sample_group": bundle["selection"]["sample_group"],
        "selected_for_phase5": bundle["selection"]["selected_for_phase5"],
        "frozen_candidate_rank": snapshot["frozen_candidate_rank"],
        "discovery_score": snapshot["discovery_score"],
        "selected_jd_count": quality["selected_raw_jd_count"],
        "independent_company_count": quality["company_count"],
        "responsibility_pattern_count": len(patterns["repeated_responsibilities"]),
        "output_pattern_count": len(patterns["repeated_outputs"]),
        "scenario_pattern_count": len(patterns["repeated_scenarios"]),
        "evidence_coverage": quality["claim_evidence_coverage"],
        "quality_flags": snapshot["quality_flags"],
        "phase5_status": bundle["phase5_status"],
    }
