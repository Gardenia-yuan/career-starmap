#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则、Embedding 与 LLM 可分级组合的语义抽取组件。

Embedding 只负责召回候选，不直接把相似标签当作事实。调用方应使用
``requires_llm_review`` 和原文证据决定是否进入 LLM 裁决或人工审核。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .prepare_cross_year_data import PositionMatcher, SkillMatcher, normalized_key, text


DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
CLAUSE_SPLIT = re.compile(r"[\r\n。！？；;]+|(?<!\d)[、](?!\d)")
NOISE_CLAUSE = re.compile(
    r"(五险一金|带薪年假|员工旅游|节日福利|简历投递|联系方式|薪资面议|"
    r"沟通能力|抗压能力|责任心|团队合作|经验者优先|相关经验)"
)


def compact_clauses(source: str, *, max_clauses: int = 48) -> List[str]:
    """把 JD 切成可追溯短片段，并过滤招聘宣传和过短文本。"""
    clauses: List[str] = []
    seen = set()
    for raw in CLAUSE_SPLIT.split(text(source)):
        clause = re.sub(r"^\s*(?:\d+[.)、：:]?|[-*•])\s*", "", raw).strip()
        clause = re.sub(r"\s+", " ", clause)
        if len(clause) < 4 or NOISE_CLAUSE.search(clause):
            continue
        key = clause.casefold()
        if key in seen:
            continue
        seen.add(key)
        clauses.append(clause[:360])
        if len(clauses) >= max_clauses:
            break
    return clauses


def _l2_normalize(matrix: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(matrix, axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    return matrix / norm


@dataclass(frozen=True)
class SemanticCandidate:
    candidate_type: str
    standard_name: str
    score: float
    evidence: str
    source: str = "embedding"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "candidate_type": self.candidate_type,
            "standard_name": self.standard_name,
            "score": round(self.score, 6),
            "evidence": self.evidence,
            "source": self.source,
        }


class LocalEmbeddingBackend:
    """延迟加载 fastembed，且把模型缓存固定在项目目录。"""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        cache_dir: Optional[Path] = None,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = Path(cache_dir or Path(".cache") / "fastembed")
        self._model: Any = None
        self._vector_cache: Dict[str, np.ndarray] = {}

    @property
    def model(self) -> Any:
        if self._model is None:
            try:
                from fastembed import TextEmbedding
            except ImportError as exc:
                raise RuntimeError(
                    "Embedding 模式需要 fastembed；请先安装 extraction 依赖。"
                ) from exc
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._model = TextEmbedding(
                model_name=self.model_name,
                cache_dir=str(self.cache_dir.resolve()),
            )
        return self._model

    def encode(self, values: Sequence[str]) -> np.ndarray:
        if not values:
            return np.empty((0, 0), dtype=np.float32)
        missing = [value for value in dict.fromkeys(values) if value not in self._vector_cache]
        if missing:
            matrix = np.asarray(list(self.model.embed(missing)), dtype=np.float32)
            matrix = _l2_normalize(matrix)
            self._vector_cache.update(zip(missing, matrix))
        return np.stack([self._vector_cache[value] for value in values])


class SemanticIndex:
    """对受控标签定义建立向量索引，返回可审计的 Top-K 候选。"""

    def __init__(
        self,
        candidate_type: str,
        documents: Mapping[str, str],
        backend: LocalEmbeddingBackend,
    ) -> None:
        self.candidate_type = candidate_type
        self.names = sorted(documents)
        self.documents = [documents[name] for name in self.names]
        self.backend = backend
        self.matrix = backend.encode(self.documents)

    def search(
        self,
        clauses: Sequence[str],
        *,
        top_k_per_clause: int = 2,
        min_score: float = 0.62,
        max_results: int = 12,
    ) -> List[SemanticCandidate]:
        if not clauses or not self.names:
            return []
        query = self.backend.encode(list(clauses))
        similarities = query @ self.matrix.T
        best: Dict[str, SemanticCandidate] = {}
        k = max(1, min(int(top_k_per_clause), len(self.names)))
        for clause_index, row in enumerate(similarities):
            indexes = np.argpartition(-row, k - 1)[:k]
            indexes = sorted(indexes, key=lambda idx: (-float(row[idx]), self.names[idx]))
            for index in indexes:
                score = float(row[index])
                if score < min_score:
                    continue
                name = self.names[index]
                candidate = SemanticCandidate(
                    candidate_type=self.candidate_type,
                    standard_name=name,
                    score=score,
                    evidence=clauses[clause_index],
                )
                previous = best.get(name)
                if previous is None or candidate.score > previous.score:
                    best[name] = candidate
        return sorted(
            best.values(),
            key=lambda item: (-item.score, item.standard_name),
        )[:max_results]


def skill_documents(skill_data: Mapping[str, Any]) -> Dict[str, str]:
    synonyms = skill_data.get("skill_synonyms", {})
    documents: Dict[str, str] = {}
    for name, definition in skill_data.get("skills", {}).items():
        aliases = [str(value) for value in synonyms.get(name, [])]
        parts = [
            f"技能名称：{name}",
            f"类别：{definition.get('category', '')}",
            f"技术层：{definition.get('layer', '')}",
        ]
        if aliases:
            parts.append("常见表达：" + "、".join(aliases[:12]))
        documents[str(name)] = "；".join(parts)
    return documents


def position_documents(position_data: Mapping[str, Any]) -> Dict[str, str]:
    family_map = position_data.get("position_family_map", {})
    return {
        str(name): "；".join(
            [
                f"岗位名称：{name}",
                f"岗位族：{family_map.get(name, '')}",
                "常见名称：" + "、".join(str(value) for value in aliases[:20]),
            ]
        )
        for name, aliases in position_data.get("position_standard", {}).items()
    }


def taxonomy_documents(
    entries: Iterable[Mapping[str, Any]],
) -> Dict[str, str]:
    documents: Dict[str, str] = {}
    for item in entries:
        name = text(item.get("standard_name"))
        if not name:
            continue
        aliases = [str(value) for value in item.get("aliases", [])]
        examples = [
            str(value)
            for field in ("included_examples", "evidence_examples")
            for value in item.get(field, [])
        ]
        documents[name] = "；".join(
            value
            for value in (
                f"标准类别：{name}",
                f"定义：{text(item.get('definition'))}",
                "常见表达：" + "、".join(aliases[:12]) if aliases else "",
                "示例：" + "；".join(examples[:3]) if examples else "",
            )
            if value
        )
    return documents


class TieredSemanticExtractor:
    """在现有高精度规则结果上增加语义候选，并生成 LLM 审核任务。"""

    def __init__(
        self,
        *,
        position_data: Dict[str, Any],
        skill_data: Dict[str, Any],
        responsibility_data: Dict[str, Any],
        scenario_data: Dict[str, Any],
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        cache_dir: Optional[Path] = None,
    ) -> None:
        self.position_data = position_data
        self.skill_data = skill_data
        self.position_matcher = PositionMatcher(position_data)
        self.skill_matcher = SkillMatcher(skill_data)
        self.backend = LocalEmbeddingBackend(model_name=model_name, cache_dir=cache_dir)
        self.skill_index = SemanticIndex(
            "skill", skill_documents(skill_data), self.backend,
        )
        self.position_index = SemanticIndex(
            "position", position_documents(position_data), self.backend,
        )
        self.responsibility_index = SemanticIndex(
            "responsibility",
            taxonomy_documents(responsibility_data.get("responsibility_taxonomy", [])),
            self.backend,
        )
        self.scenario_index = SemanticIndex(
            "scenario",
            taxonomy_documents(scenario_data.get("scenario_dictionary", [])),
            self.backend,
        )

    def extract_candidates(
        self,
        *,
        raw_title: str,
        description: str,
        skill_threshold: float = 0.64,
        position_threshold: float = 0.72,
        responsibility_threshold: float = 0.66,
        scenario_threshold: float = 0.68,
    ) -> Dict[str, Any]:
        clauses = compact_clauses(description)
        rule_position = self.position_matcher.match(raw_title, "")
        rule_skills = self.skill_matcher.match(description)
        rule_skill_names = {str(item["standard_name"]) for item in rule_skills}

        semantic_skills = [
            candidate
            for candidate in self.skill_index.search(
                clauses,
                top_k_per_clause=2,
                min_score=skill_threshold,
                max_results=16,
            )
            if candidate.standard_name not in rule_skill_names
        ]
        semantic_positions = self.position_index.search(
            [raw_title] if raw_title else [],
            top_k_per_clause=5,
            min_score=position_threshold,
            max_results=5,
        )
        responsibilities = self.responsibility_index.search(
            clauses,
            top_k_per_clause=2,
            min_score=responsibility_threshold,
            max_results=12,
        )
        scenarios = self.scenario_index.search(
            clauses,
            top_k_per_clause=2,
            min_score=scenario_threshold,
            max_results=8,
        )
        requires_llm = bool(
            semantic_skills
            or rule_position.get("pending")
            or len(semantic_positions) > 1
        )
        return {
            "raw_title": raw_title,
            "rule_position": rule_position,
            "rule_skills": rule_skills,
            "semantic_skill_candidates": [row.as_dict() for row in semantic_skills],
            "semantic_position_candidates": [row.as_dict() for row in semantic_positions],
            "semantic_responsibility_candidates": [
                row.as_dict() for row in responsibilities
            ],
            "semantic_scenario_candidates": [row.as_dict() for row in scenarios],
            "requires_llm_review": requires_llm,
            "embedding_model": self.backend.model_name,
        }


def build_llm_task(
    *,
    task_id: str,
    raw_title: str,
    description: str,
    candidates: Mapping[str, Any],
) -> Dict[str, Any]:
    """构造只允许基于候选和原文证据裁决的紧凑任务。"""
    skill_names = sorted({
        str(row.get("standard_name"))
        for key in ("rule_skills", "semantic_skill_candidates")
        for row in candidates.get(key, [])
        if row.get("standard_name")
    })
    position_names = sorted({
        str(row.get("standard_name"))
        for row in candidates.get("semantic_position_candidates", [])
        if row.get("standard_name")
    })
    rule_position = candidates.get("rule_position", {})
    if rule_position.get("name") and not rule_position.get("pending"):
        position_names.append(str(rule_position["name"]))
    position_names = sorted(set(position_names))
    return {
        "task_id": task_id,
        "raw_title": raw_title,
        "jd_text": description[:5000],
        "allowed_position_labels": position_names[:8],
        "allowed_skill_labels": skill_names[:24],
        "allowed_responsibility_labels": [
            str(row["standard_name"])
            for row in candidates.get("semantic_responsibility_candidates", [])[:12]
        ],
        "allowed_scenario_labels": [
            str(row["standard_name"])
            for row in candidates.get("semantic_scenario_candidates", [])[:8]
        ],
        "instruction": (
            "只能从allowed标签中选择。每个选择必须给出JD中的连续原文证据；"
            "仅提到、否定、公司宣传、软性要求或无关业务描述不得选择。"
        ),
    }


LLM_SYSTEM_PROMPT = """你是招聘JD结构化审核员。请判断候选岗位、技能、职责和场景是否被JD原文明确表达。
必须返回JSON对象：
{"task_id":"...", "position":{"name":"", "confidence":0-1, "evidence":""},
"skills":[{"name":"","confidence":0-1,"evidence":""}],
"responsibilities":[{"name":"","confidence":0-1,"evidence":""}],
"scenarios":[{"name":"","confidence":0-1,"evidence":""}]}
规则：
1. 只能使用任务中的allowed标签；无法确认则不输出。
2. evidence必须是JD中的连续原文，不得改写。
3. 技能必须是任职者需要使用、掌握或实际承担工作所必需的技术能力。
4. “了解/关注”可以保留但置信度不高于0.75；否定、福利、宣传、纯软能力不得保留。
5. 岗位名称优先依据招聘岗位标题，职责和技能仅用于消歧。"""


def validate_llm_result(
    task: Mapping[str, Any],
    result: Mapping[str, Any],
    *,
    min_confidence: float = 0.72,
) -> Dict[str, Any]:
    """验证标签白名单、证据逐字存在和置信度，阻止模型自由扩写。"""
    jd = text(task.get("jd_text"))
    accepted: Dict[str, Any] = {
        "task_id": str(task.get("task_id") or ""),
        "position": None,
        "skills": [],
        "responsibilities": [],
        "scenarios": [],
        "rejected": [],
    }
    groups = {
        "skills": set(task.get("allowed_skill_labels") or []),
        "responsibilities": set(task.get("allowed_responsibility_labels") or []),
        "scenarios": set(task.get("allowed_scenario_labels") or []),
    }
    for group, allowed in groups.items():
        for item in result.get(group, []) if isinstance(result.get(group), list) else []:
            name = text(item.get("name"))
            evidence = text(item.get("evidence"))
            try:
                confidence = float(item.get("confidence") or 0)
            except (TypeError, ValueError):
                confidence = 0.0
            valid = name in allowed and evidence in jd and confidence >= min_confidence
            if valid:
                accepted[group].append({
                    "name": name,
                    "confidence": confidence,
                    "evidence": evidence,
                })
            else:
                accepted["rejected"].append({
                    "group": group,
                    "name": name,
                    "reason": "label_or_evidence_or_confidence_invalid",
                })
    position = result.get("position")
    if isinstance(position, dict):
        name = text(position.get("name"))
        evidence = text(position.get("evidence"))
        try:
            confidence = float(position.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        if (
            name in set(task.get("allowed_position_labels") or [])
            and evidence
            and (
                evidence in text(task.get("raw_title"))
                or evidence in jd
            )
            and confidence >= min_confidence
        ):
            accepted["position"] = {
                "name": name,
                "confidence": confidence,
                "evidence": evidence,
            }
    return accepted


def task_fingerprint(task: Mapping[str, Any]) -> str:
    payload = json.dumps(task, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
