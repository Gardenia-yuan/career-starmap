"""Phase 5 semantic enrichment ported from ``candidate-main-pipeline-v1``.

The source algorithm is kept request-scoped here: it segments JD clauses,
extracts responsibilities, scenarios, outputs, and skill context only from
exact raw spans, validates every claim-to-evidence link, and aggregates a
compact audit trace.  File caches and output writers from the historical
batch runner are deliberately not part of this platform adapter.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence


PHASE5_SCHEMA_VERSION = "candidate_semantic_evidence_v1"
LOCAL_MODEL = "local_rule_evidence_extractor_v3_request_scoped"


def canonical_hash(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _normalized_evidence_id(value: Any) -> str:
    return "" if value is None else str(value).strip()


def evidence_ids(evidence_records: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return unique, non-blank evidence identifiers deterministically."""

    return sorted({
        evidence_id
        for record in evidence_records
        if (evidence_id := _normalized_evidence_id(record.get("evidence_id")))
    })


def select_supporting_jds(
    support_jd_ids: Sequence[str],
    metadata: Mapping[str, Mapping[str, Any]],
    duplicate_map: Mapping[str, Mapping[str, Any]],
    candidate_skill_ids: Sequence[str],
    target_count: int = 10,
) -> list[dict[str, Any]]:
    """Port of the source duplicate-aware, diversity-first support sampler."""

    if target_count < 1:
        raise ValueError("target_count must be positive")
    pool: list[dict[str, Any]] = []
    for raw_jd_id in support_jd_ids:
        jd_id = str(raw_jd_id)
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
        skills = {
            str(value).strip()
            for value in row.get("unique_skill_ids") or []
            if str(value).strip()
        }
        pool.append({
            "jd_id": jd_id,
            "duplicate_cluster_id": cluster_id,
            "representative_jd_id": str(
                duplicate.get("representative_jd_id") or jd_id
            ),
            "company": str(row.get("company") or row.get("company_name") or ""),
            "raw_job_title": str(row.get("raw_job_title") or ""),
            "skill_ids": sorted(skills),
            "source_name": str(row.get("source_name") or ""),
        })

    candidate_skills = {str(value) for value in candidate_skill_ids}
    by_cluster: dict[str, dict[str, Any]] = {}
    for item in pool:
        current = by_cluster.get(item["duplicate_cluster_id"])
        overlap = len(set(item["skill_ids"]) & candidate_skills)
        current_overlap = len(set(current["skill_ids"]) & candidate_skills) if current else -1
        if current is None or (-overlap, item["jd_id"]) < (-current_overlap, current["jd_id"]):
            by_cluster[item["duplicate_cluster_id"]] = item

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
            score = (
                int(bool(item["company"] and item["company"] not in seen_companies)),
                int(bool(item["raw_job_title"] and item["raw_job_title"] not in seen_titles)),
                int(bool(combo and combo not in seen_combos)),
                len(set(combo) - covered_skills),
                item["jd_id"],
            )
            scored.append((score, item))
        scored.sort(key=lambda pair: (
            -pair[0][0], -pair[0][1], -pair[0][2], -pair[0][3], pair[0][4]
        ))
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
    ("候选分子或先导化合物", ("候选分子", "先导化合物"), ("生成", "发现", "筛选", "设计", "获得", "输出", "交付")),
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
    lowered = text.casefold()
    return any(term.casefold() in lowered for term in terms)


def is_explicit_duty_clause(clause: str) -> bool:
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
        "evidence_text": text[start:end],
        "evidence_span": {"start": start, "end": end},
    }


def extract_semantic_payload(
    jd: Mapping[str, Any],
    candidate_skills: Sequence[Mapping[str, str]],
    *,
    assume_evidence_context: bool = False,
) -> dict[str, Any]:
    """Extract the source schema while proving every claim is an exact span."""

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
        if assume_evidence_context and section == "OTHER_CONTEXT" and explicit_duty:
            section = "RESPONSIBILITY_CONTEXT"
        if section == "RESPONSIBILITY_CONTEXT" and explicit_action and explicit_duty:
            for normalized_name, objects, actions in RESPONSIBILITY_PATTERNS:
                if _contains_any(clause, objects) and _contains_any(clause, actions):
                    evidence_id = add_evidence("RESPONSIBILITY", start, end)
                    responsibilities.append({
                        "responsibility_id": f"RSP_{canonical_hash([jd_id, normalized_name, start])[:12].upper()}",
                        "normalized_name": normalized_name,
                        "claim": clause,
                        "evidence_ids": [evidence_id],
                        "evidence_text": clause,
                        "evidence_span": {"start": start, "end": end},
                        "confidence": 0.9,
                        "extraction_method": LOCAL_MODEL,
                    })
            for scenario_name, terms in SCENARIO_PATTERNS:
                if _contains_any(clause, terms):
                    evidence_id = add_evidence("SCENARIO", start, end)
                    scenarios.append({
                        "scenario_id": f"SCN_{canonical_hash([jd_id, scenario_name, start])[:12].upper()}",
                        "scenario_name": scenario_name,
                        "claim": clause,
                        "evidence_ids": [evidence_id],
                        "confidence": 0.9,
                        "extraction_method": LOCAL_MODEL,
                    })
            for output_name, objects, actions in OUTPUT_PATTERNS:
                if _contains_any(clause, objects) and _contains_any(clause, actions):
                    evidence_id = add_evidence("BUSINESS_OUTPUT", start, end)
                    outputs.append({
                        "business_output_id": f"OUT_{canonical_hash([jd_id, output_name, start])[:12].upper()}",
                        "output_name": output_name,
                        "claim": clause,
                        "evidence_ids": [evidence_id],
                        "confidence": 0.9,
                        "extraction_method": LOCAL_MODEL,
                    })

    normalized = jd.get("normalized_skills") or []
    mentions_by_standard: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for item in normalized:
        standard = str(item.get("standard_name") or "")
        raw = str(item.get("raw_skill") or standard)
        skill_id = str(item.get("skill_id") or "")
        if standard:
            mentions_by_standard[standard.casefold()].append((raw, skill_id))
    for skill in candidate_skills:
        skill_name = str(skill.get("skill_name") or "")
        fallback_id = str(skill.get("skill_id") or "")
        candidates = mentions_by_standard.get(skill_name.casefold(), []) or [(skill_name, fallback_id)]
        for raw_name, skill_id in candidates:
            if not raw_name:
                continue
            match = re.search(re.escape(raw_name), text, flags=re.IGNORECASE)
            if not match:
                continue
            start, end, context = next(
                ((s, e, value) for s, e, value in spans if s <= match.start() < e),
                (match.start(), match.end(), text[match.start():match.end()]),
            )
            evidence_id = add_evidence("SKILL_CONTEXT", start, end)
            skill_contexts.append({
                "skill_id": skill_id or fallback_id,
                "skill_name": skill_name,
                "context": context,
                "context_type": context_type(text, match.start()),
                "evidence_ids": [evidence_id],
                "confidence": 1.0,
                "extraction_method": "exact_raw_span_match",
            })
            break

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
    collections = (
        ("responsibilities", "claim", "RESPONSIBILITY"),
        ("scenarios", "claim", "SCENARIO"),
        ("business_outputs", "claim", "BUSINESS_OUTPUT"),
        ("skill_contexts", "context", "SKILL_CONTEXT"),
    )
    for key, _claim, _kind in collections:
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Phase 5 schema field must be an array: {key}")
    if not isinstance(payload.get("evidence"), list):
        raise ValueError("Phase 5 schema field must be an array: evidence")
    evidence_by_id: dict[str, Mapping[str, Any]] = {}
    for item in payload["evidence"]:
        evidence_id = _normalized_evidence_id(item.get("evidence_id"))
        if not evidence_id or evidence_id in evidence_by_id:
            raise ValueError("evidence_id must be present and unique")
        span = item.get("evidence_span") or {}
        start, end = span.get("start"), span.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(jd_text):
            raise ValueError(f"invalid evidence span: {evidence_id}")
        if jd_text[start:end] != item.get("evidence_text"):
            raise ValueError(f"evidence text is not an exact raw-JD span: {evidence_id}")
        evidence_by_id[evidence_id] = item
    for collection, claim_field, expected_type in collections:
        for item in payload[collection]:
            if not str(item.get(claim_field) or "").strip():
                raise ValueError(f"{collection} claim requires non-empty text")
            refs = item.get("evidence_ids")
            if not isinstance(refs, list) or not refs:
                raise ValueError(f"{collection} claim requires evidence_ids")
            for raw_id in refs:
                evidence_id = _normalized_evidence_id(raw_id)
                evidence_item = evidence_by_id.get(evidence_id)
                if evidence_item is None:
                    raise ValueError(f"unknown evidence_id: {raw_id}")
                if evidence_item.get("evidence_type") != expected_type:
                    raise ValueError(
                        f"{collection} cannot use {evidence_item.get('evidence_type')} evidence"
                    )


def _candidate_skill_records(candidate: Mapping[str, Any]) -> list[dict[str, str]]:
    names = [
        str(value).strip()
        for value in [
            *(candidate.get("required_skills") or []),
            *(candidate.get("bonus_skills") or []),
        ]
        if str(value).strip()
    ]
    return [{"skill_id": "", "skill_name": name} for name in dict.fromkeys(names)]


def _aggregate_trace_patterns(
    observations: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, set[str]]] = {}
    for item in observations:
        pattern_name = str(item.get("pattern_name") or "").strip()
        evidence_id = _normalized_evidence_id(item.get("evidence_id"))
        if not pattern_name or not evidence_id:
            continue
        target = grouped.setdefault(
            pattern_name, {"evidence_ids": set(), "jd_ids": set()}
        )
        target["evidence_ids"].add(evidence_id)
        jd_id = str(item.get("jd_id") or "").strip()
        if jd_id:
            target["jd_ids"].add(jd_id)
    patterns = [
        {
            "pattern_name": pattern_name,
            "independent_evidence_count": len(values["evidence_ids"]),
            "independent_jd_count": len(values["jd_ids"]),
            "evidence_ids": sorted(values["evidence_ids"]),
            "jd_ids": sorted(values["jd_ids"]),
        }
        for pattern_name, values in grouped.items()
        if len(values["evidence_ids"]) >= 2
    ]
    return sorted(
        patterns,
        key=lambda item: (
            -item["independent_evidence_count"],
            -item["independent_jd_count"],
            item["pattern_name"],
        ),
    )


def _select_request_scoped_evidence(
    candidate: Mapping[str, Any],
    evidence_records: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Collapse duplicate units and run the source diversity sampler in memory."""

    prepared: list[dict[str, Any]] = []
    for index, record in enumerate(evidence_records, start=1):
        source_evidence_id = _normalized_evidence_id(record.get("evidence_id"))
        if not source_evidence_id:
            continue
        prepared.append({
            **dict(record),
            "jd_id": str(record.get("jd_id") or f"evidence_{index}"),
            "_source_evidence_id": source_evidence_id,
        })

    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for index, record in enumerate(prepared):
        duplicate_key = str(
            record.get("duplicate_cluster_id")
            or record.get("content_hash")
            or record["jd_id"]
        ).strip()
        grouped[duplicate_key].append((index, record))

    representative_ids: set[str] = set()
    representative_by_cluster: dict[str, str] = {}
    for duplicate_key, members in grouped.items():
        members.sort(key=lambda item: (
            str(item[1].get("source_version_id") or ""),
            str(item[1].get("jd_id") or ""),
            item[0],
        ))
        representative_id = str(members[0][1]["jd_id"])
        representative_ids.add(representative_id)
        representative_by_cluster[duplicate_key] = representative_id

    metadata = {str(record["jd_id"]): record for record in prepared}
    duplicate_map: dict[str, dict[str, Any]] = {}
    for record in prepared:
        duplicate_key = str(
            record.get("duplicate_cluster_id")
            or record.get("content_hash")
            or record["jd_id"]
        ).strip()
        jd_id = str(record["jd_id"])
        duplicate_map[jd_id] = {
            "duplicate_cluster_id": duplicate_key,
            "representative_jd_id": representative_by_cluster[duplicate_key],
            "counts_as_independent_support": jd_id in representative_ids,
        }
    target_count = min(10, len(representative_ids))
    selected_metadata = (
        select_supporting_jds(
            [str(record["jd_id"]) for record in prepared],
            metadata,
            duplicate_map,
            [
                str(value).strip()
                for value in candidate.get("skill_ids") or []
                if str(value).strip()
            ],
            target_count=target_count,
        )
        if target_count
        else []
    )
    selected = [metadata[item["jd_id"]] for item in selected_metadata]
    return selected, {
        "input_record_count": len(prepared),
        "independent_duplicate_unit_count": len(representative_ids),
        "duplicate_record_count": len(prepared) - len(representative_ids),
        "selected_representative_count": len(selected),
    }


def build_candidate_semantic_trace(
    candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Run the Phase 5 extractor in memory and emit a non-governing trace."""

    valid_ids = evidence_ids(evidence_records)
    selected_records, pipeline_counts = _select_request_scoped_evidence(
        candidate, evidence_records
    )
    skills = _candidate_skill_records(candidate)
    category_ids: dict[str, set[str]] = {
        "responsibilities": set(),
        "scenarios": set(),
        "business_outputs": set(),
        "skill_contexts": set(),
    }
    pattern_observations: dict[str, list[dict[str, Any]]] = {
        "responsibilities": [],
        "scenarios": [],
        "business_outputs": [],
    }
    claim_count = 0
    evidenced_claim_count = 0
    validated_record_count = 0
    executed_stages = [
        "collapse_duplicate_units",
        "select_supporting_jds",
    ]
    for index, record in enumerate(selected_records, start=1):
        source_evidence_id = _normalized_evidence_id(record.get("evidence_id"))
        if not source_evidence_id:
            continue
        text = next(
            (
                str(record.get(field) or "").strip()
                for field in ("jd_text", "evidence_text", "text", "raw_span")
                if str(record.get(field) or "").strip()
            ),
            "",
        )
        if not text:
            continue
        payload = extract_semantic_payload(
            {
                **dict(record),
                "jd_id": str(record.get("jd_id") or f"evidence_{index}"),
                "jd_text": text,
            },
            skills,
            assume_evidence_context=True,
        )
        validated_record_count += 1
        for collection in category_ids:
            claims = payload[collection]
            claim_count += len(claims)
            evidenced_claim_count += sum(bool(item.get("evidence_ids")) for item in claims)
            if claims:
                category_ids[collection].add(source_evidence_id)
        jd_id = str(record.get("jd_id") or f"evidence_{index}")
        for item in payload["responsibilities"]:
            pattern_observations["responsibilities"].append({
                "pattern_name": item.get("normalized_name"),
                "evidence_id": source_evidence_id,
                "jd_id": jd_id,
            })
        for item in payload["scenarios"]:
            pattern_observations["scenarios"].append({
                "pattern_name": item.get("scenario_name"),
                "evidence_id": source_evidence_id,
                "jd_id": jd_id,
            })
        for item in payload["business_outputs"]:
            pattern_observations["business_outputs"].append({
                "pattern_name": item.get("output_name"),
                "evidence_id": source_evidence_id,
                "jd_id": jd_id,
            })

    if validated_record_count:
        executed_stages.extend([
            "extract_semantic_payload",
            "validate_semantic_extraction_payload",
            "aggregate_repeated_patterns",
        ])
        execution_mode = "request_scoped_deterministic_rules"
        repeated_responsibilities = _aggregate_trace_patterns(
            pattern_observations["responsibilities"]
        )
        repeated_scenarios = _aggregate_trace_patterns(
            pattern_observations["scenarios"]
        )
        repeated_outputs = _aggregate_trace_patterns(
            pattern_observations["business_outputs"]
        )
    else:
        execution_mode = "metadata_only_no_semantic_input"
        repeated_responsibilities = []
        repeated_scenarios = []
        repeated_outputs = []

    return {
        "algorithm": "phase5_rule_evidence_extractor",
        "schema_version": PHASE5_SCHEMA_VERSION,
        "source_ref": "686350c",
        "candidate_id": candidate.get("candidate_id"),
        "evidence_ids": valid_ids,
        "pipeline_execution": {
            "steps": executed_stages,
            "executed_stages": executed_stages,
            **pipeline_counts,
            "selection_policy": (
                "duplicate_cluster_unique_then_company_title_skill_combo_diversity"
            ),
        },
        "responsibility_evidence_ids": sorted(category_ids["responsibilities"]),
        "duty_evidence_ids": sorted(category_ids["responsibilities"]),
        "scenario_evidence_ids": sorted(category_ids["scenarios"]),
        "output_evidence_ids": sorted(category_ids["business_outputs"]),
        "skill_context_evidence_ids": sorted(category_ids["skill_contexts"]),
        "cross_evidence_patterns": {
            "repeated_responsibilities": repeated_responsibilities,
            "repeated_scenarios": repeated_scenarios,
            "repeated_outputs": repeated_outputs,
        },
        "claim_count": claim_count,
        "evidenced_claim_count": evidenced_claim_count,
        "validated_record_count": validated_record_count,
        "all_claims_evidence_bound": bool(
            claim_count > 0 and evidenced_claim_count == claim_count
        ),
        "exact_raw_span_validation": bool(validated_record_count),
        "execution_mode": execution_mode,
        "offline_deterministic": True,
        "formal_dictionary_write": False,
    }
