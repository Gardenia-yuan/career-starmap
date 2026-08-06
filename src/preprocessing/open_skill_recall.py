#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-first open skill recall and dictionary normalization.

The first LLM never sees dictionary candidates and extracts literal skill spans
from the JD. Exact aliases become strong candidates and unmatched spans use
embedding top-k retrieval; every span then passes a second LLM evidence and
normalization decision.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Sequence

from .prepare_cross_year_data import text


OPEN_SKILL_EXTRACTION_PROMPT = """你是招聘JD技能实体抽取器。直接从JD原文抽取任职者需要掌握、使用或实践的全部原子技能，不依赖任何技能字典或候选白名单。
只返回JSON：
{"task_id":"...","spans":[
{"raw_span":"原文连续短语","evidence":"包含该短语的原文连续片段",
"label_type":"hard_skill|method_capability|responsibility|soft_skill|noise",
"requirement_status":"required|preferred|mentioned|negated","confidence":0到1}
]}

规则：
1. raw_span和evidence必须逐字出现在JD正文，禁止依据岗位名、行业常识或隐含知识补充。
2. 编程语言、框架、工具、平台、数据库、协议、算法、模型、工程方法属于hard_skill。
3. 数据分析、数据挖掘、特征工程、统计分析等明确要求掌握或使用时属于method_capability。
4. “负责开发/维护/沟通/交付”等工作动作本身不是技能，标为responsibility。
5. 软性能力、公司宣传、业务名词、学历专业、福利和否定项不得作为技能。
6. 并列项必须拆成原子span；同一技能只输出一次。
7. 输出所有具有明确证据的技能，不得因为数量限制截断，也不得为了增加数量猜测。
8. evidence尽量控制在120字以内；无明确技能时返回空spans。"""


SKILL_NORMALIZATION_PROMPT = """你是技能标准化审核员。输入包含一个已经过逐字证据校验的原文技能，以及Embedding从现有技能字典召回的候选。
只返回JSON：
{"normalization_task_id":"...","decision":"map|unmapped|reject",
"standard_name":"","confidence":0到1,"reason":"简短理由"}

规则：
1. map只能选择candidate_standards中的standard_name，必须与raw_span表达同一技能；上下位词、相关技术或同一场景不等于同义。
2. raw_span确实是技能但候选都不等价时返回unmapped，不得强行归到最相似词。
3. raw_span其实是职责、软要求、业务对象或噪声时返回reject。
4. evidence只用于语义消歧，不得据此创造候选列表之外的标准词。
5. 缩写、大小写、中文译名和明确产品别名可以map；仅“语义相关”必须unmapped。"""


SKILL_TYPES = {"hard_skill", "method_capability"}
REQUIREMENT_STATUSES = {"required", "preferred", "mentioned", "negated"}
ALL_LABEL_TYPES = SKILL_TYPES | {"responsibility", "soft_skill", "noise"}


def compact_norm(value: str) -> str:
    return re.sub(r"[\s_·\-—/（）()【】\[\]{}]+", "", value).casefold()


def extraction_task_id(
    year: int,
    company: str,
    raw_title: str,
    jd_text: str,
) -> str:
    payload = "\x1f".join((str(year), company, raw_title, jd_text))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest().upper()


def build_extraction_task(
    *,
    task_id: str,
    raw_title: str,
    jd_text: str,
) -> Dict[str, Any]:
    return {
        "task_id": task_id,
        "raw_title": raw_title,
        "jd_text": jd_text[:12000],
    }


def validate_open_spans(
    task: Mapping[str, Any],
    result: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """Reject hallucinated, malformed and duplicate spans."""

    jd_text = text(task.get("jd_text"))
    accepted: List[Dict[str, Any]] = []
    seen = set()
    values = result.get("spans")
    if not isinstance(values, list):
        return accepted
    for item in values:
        if not isinstance(item, Mapping):
            continue
        raw_span = text(item.get("raw_span"))
        evidence = text(item.get("evidence"))
        label_type = text(item.get("label_type"))
        status = text(item.get("requirement_status"))
        if (
            not raw_span
            or raw_span not in jd_text
            or not evidence
            or evidence not in jd_text
            or raw_span not in evidence
            or label_type not in ALL_LABEL_TYPES
            or status not in REQUIREMENT_STATUSES
        ):
            continue
        try:
            confidence = min(1.0, max(0.0, float(item.get("confidence") or 0)))
        except (TypeError, ValueError):
            confidence = 0.0
        key = (compact_norm(raw_span), label_type, status)
        if not key[0] or key in seen:
            continue
        seen.add(key)
        accepted.append({
            "raw_span": raw_span,
            "evidence": evidence,
            "label_type": label_type,
            "requirement_status": status,
            "extraction_confidence": confidence,
        })
    return accepted


def exact_skill_lookup(skill_data: Mapping[str, Any]) -> Dict[str, str]:
    lookup: Dict[str, str] = {}
    synonyms = skill_data.get("skill_synonyms", {})
    for standard in skill_data.get("skills", {}):
        for value in [standard, *list(synonyms.get(standard, []))]:
            key = compact_norm(str(value))
            if key:
                lookup.setdefault(key, str(standard))
    return lookup


def normalization_task_id(
    extraction_id: str,
    raw_span: str,
    evidence: str,
) -> str:
    payload = "\x1f".join((extraction_id, raw_span, evidence))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest().upper()


def build_normalization_task(
    *,
    extraction_id: str,
    span: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    task_id = normalization_task_id(
        extraction_id,
        str(span["raw_span"]),
        str(span["evidence"]),
    )
    return {
        "task_id": task_id,
        "normalization_task_id": task_id,
        "source_task_id": extraction_id,
        "raw_span": span["raw_span"],
        "evidence": span["evidence"],
        "label_type": span["label_type"],
        "requirement_status": span["requirement_status"],
        "extraction_confidence": span["extraction_confidence"],
        "candidate_standards": [
            {
                "standard_name": str(item["standard_name"]),
                "embedding_score": round(float(item["embedding_score"]), 6),
                "dictionary_text": str(item.get("dictionary_text") or ""),
            }
            for item in candidates
        ],
    }


def validate_normalization(
    task: Mapping[str, Any],
    result: Mapping[str, Any],
) -> Dict[str, Any]:
    allowed = {
        str(item.get("standard_name"))
        for item in task.get("candidate_standards", [])
        if item.get("standard_name")
    }
    decision = text(result.get("decision"))
    standard_name = text(result.get("standard_name"))
    try:
        confidence = min(1.0, max(0.0, float(result.get("confidence") or 0)))
    except (TypeError, ValueError):
        confidence = 0.0
    if decision not in {"map", "unmapped", "reject"}:
        decision = "unmapped"
        confidence = 0.0
    if decision == "map" and standard_name not in allowed:
        decision = "unmapped"
        standard_name = ""
        confidence = 0.0
    if decision != "map":
        standard_name = ""
    return {
        "normalization_task_id": str(task.get("normalization_task_id") or ""),
        "source_task_id": str(task.get("source_task_id") or ""),
        "raw_span": str(task.get("raw_span") or ""),
        "evidence": str(task.get("evidence") or ""),
        "label_type": str(task.get("label_type") or ""),
        "requirement_status": str(task.get("requirement_status") or ""),
        "extraction_confidence": float(task.get("extraction_confidence") or 0),
        "decision": decision,
        "standard_name": standard_name,
        "normalization_confidence": confidence,
        "reason": text(result.get("reason")),
    }


def is_output_skill(span: Mapping[str, Any], minimum_confidence: float) -> bool:
    return (
        span.get("label_type") in SKILL_TYPES
        and span.get("requirement_status") in {"required", "preferred", "mentioned"}
        and float(span.get("extraction_confidence") or 0) >= minimum_confidence
    )


def deduplicate_unmapped(rows: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    best: Dict[tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        key = (
            str(row.get("source_task_id") or ""),
            compact_norm(str(row.get("raw_span") or "")),
        )
        if not key[1]:
            continue
        item = dict(row)
        previous = best.get(key)
        if previous is None or float(item.get("extraction_confidence") or 0) > float(
            previous.get("extraction_confidence") or 0
        ):
            best[key] = item
    return sorted(
        best.values(),
        key=lambda row: (
            str(row.get("source_task_id") or ""),
            -float(row.get("extraction_confidence") or 0),
            str(row.get("raw_span") or ""),
        ),
    )
