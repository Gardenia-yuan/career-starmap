#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""流式准备 2020—2026 跨年 JD：规则优先、保留年度、只做精确去重。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple


def text(value: Any) -> str:
    """空值/NaN → 空字符串。"""
    if value is None:
        return ""
    value = str(value).strip()
    return "" if value.lower() == "nan" else value


def normalized_key(value: str) -> str:
    """去空白标点、小写化，用于字典键匹配。"""
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", value.lower())


def stable_id(prefix: str, value: str, width: int = 12) -> str:
    """SHA1 前缀 ID 生成。"""
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:width].upper()
    return f"{prefix}_{digest}"


def load_json(path: Path) -> Dict[str, Any]:
    """读 JSON 文件。"""
    return json.loads(path.read_text(encoding="utf-8"))


class PositionMatcher:
    """岗位名称归一化匹配器。"""

    def __init__(self, data: Dict[str, Any]) -> None:
        standards = data.get("position_standard", {})
        self.standard_names = set(standards)
        self.exact: Dict[str, str] = {}
        aliases = []
        for standard, values in standards.items():
            for alias in [standard] + list(values):
                key = normalized_key(str(alias))
                if key:
                    self.exact.setdefault(key, standard)
                    aliases.append((key, standard))
        self.aliases = sorted(set(aliases), key=lambda item: (-len(item[0]), item[0]))

    def match(self, raw_title: str, supplied_standard: str) -> Dict[str, Any]:
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            if key in self.exact:
                name = self.exact[key]
                return {"name": name, "confidence": 0.96, "pending": False, "method": "dictionary_exact"}
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            for alias, standard in self.aliases:
                if len(alias) >= 3 and alias in key:
                    return {"name": standard, "confidence": 0.82, "pending": False, "method": "dictionary_substring"}
        fallback = supplied_standard or raw_title or "待归一化岗位"
        return {"name": fallback, "confidence": 0.62, "pending": True, "method": "source_fallback"}


def short_patterns(item: Dict[str, Any], id_field: str) -> Tuple[str, str, List[str]]:
    """从字典条目提取匹配模式 (id, name, patterns)。"""
    item_id = text(item.get(id_field))
    name = text(item.get("standard_name"))
    patterns = []
    for value in [name] + list(item.get("aliases") or []):
        value = text(value)
        if 2 <= len(value) <= 40:
            patterns.append(value)
    return item_id, name, sorted(set(patterns), key=lambda value: (-len(value), value))


def evidence_snippet(source: str, patterns: Iterable[str], radius: int = 100) -> Tuple[str, Optional[str]]:
    """在原文中查找证据片段。"""
    lower = source.lower()
    best: Optional[Tuple[int, str]] = None
    for pattern in patterns:
        index = lower.find(pattern.lower())
        if index >= 0 and (best is None or index < best[0]):
            best = (index, pattern)
    if best is None:
        return "", None
    start = max(0, best[0] - radius)
    end = min(len(source), best[0] + len(best[1]) + radius)
    return source[start:end].strip(), best[1]


def match_taxonomy(source: str, taxonomy: Sequence[Tuple[str, str, List[str]]], limit: int) -> List[Dict[str, Any]]:
    """将原文匹配到词典分类体系。"""
    matches = []
    for item_id, name, patterns in taxonomy:
        snippet, matched = evidence_snippet(source, patterns)
        if matched:
            matches.append((source.lower().find(matched.lower()), {
                "id": item_id,
                "name": name,
                "evidence": snippet,
                "matched_alias": matched,
            }))
    matches.sort(key=lambda row: (row[0], row[1]["id"]))
    return [row for _, row in matches[:limit]]


def normalize_education(raw: str) -> Dict[str, Any]:
    """学历归一化。"""
    levels = {"不限": 0, "高中": 1, "中专": 1, "大专": 2, "本科": 3, "硕士": 4, "博士": 5}
    matched = next((name for name in ("博士", "硕士", "本科", "大专", "中专", "高中", "不限") if name in raw), None)
    return {
        "raw_education": raw,
        "normalized_min_education": matched,
        "education_level": levels.get(matched) if matched else None,
        "confidence": 0.9 if matched else 0.0,
    }


def normalize_experience(raw: str) -> Dict[str, Any]:
    """经验年限归一化。"""
    numbers = [int(item) for item in re.findall(r"\d+", raw)]
    minimum = numbers[0] if numbers else (0 if "不限" in raw or "应届" in raw else None)
    maximum = numbers[1] if len(numbers) > 1 else None
    return {
        "raw_experience": raw,
        "min_years": minimum,
        "max_years": maximum,
        "experience_type": "应届/不限" if minimum == 0 else "社会招聘",
        "confidence": 0.85 if minimum is not None else 0.0,
    }


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
try:
    from ..common.data_isolation import assert_allowed_path, source_manifest
    from ..common.dictionary_paths import dictionary_paths
    from .skill_extraction_router import route_skill_extraction
except ImportError:
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from common.data_isolation import assert_allowed_path, source_manifest
    from common.dictionary_paths import dictionary_paths
    from preprocessing.skill_extraction_router import route_skill_extraction

PRODUCTION_DICTIONARIES = dictionary_paths("production")
DEFAULT_INPUT_DIR = ROOT / "data" / "raw"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" / "cross_year_2020_2026"
DEFAULT_POSITION_DICT = PRODUCTION_DICTIONARIES["position"]
DEFAULT_SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
DEFAULT_RESPONSIBILITY_DICT = PRODUCTION_DICTIONARIES["responsibility"]
DEFAULT_SCENARIO_DICT = PRODUCTION_DICTIONARIES["scenario"]


AMBIGUOUS_SHORT_ALIASES = {"es", "py", "go", "r", "c", "cv", "ai", "tf", "缓存"}
CASE_SENSITIVE_SKILL_ALIASES = {"SOC", "SoC", "CAN"}
CONTEXTUAL_SKILL_ALIASES = {
    # “智能体”是 Agent 的常用中文表达，但必须结合上下文消歧，不能把
    # “智能体验顾问”、游戏 NPC 或传统多智能体研究直接当成 LLM Agent。
    "Agent": ["智能体"],
}
CONTEXT_GUARDED_SKILL_ALIASES = {
    ("CAN总线", "can"): re.compile(
        r"CAN\s*(?:总线|协议|通信|接口)|CANopen|车载|汽车|嵌入式|ECU|MCU|总线",
        flags=re.IGNORECASE,
    ),
    ("Hadoop YARN", "yarn"): re.compile(
        r"Hadoop|HDFS|MapReduce|Spark|Flink|大数据|资源调度|资源管理",
        flags=re.IGNORECASE,
    ),
    ("Spring Framework", "spring"): re.compile(
        r"Java|Spring\s*(?:Boot|Cloud|MVC|Framework)|MyBatis|Hibernate|后端|微服务",
        flags=re.IGNORECASE,
    ),
    ("模型预测控制", "mpc"): re.compile(
        r"模型预测控制|控制算法|自动控制|机器人|轨迹|车辆控制|控制器",
        flags=re.IGNORECASE,
    ),
    ("访问控制列表", "acl"): re.compile(
        r"访问控制|网络|路由|交换机|防火墙|VLAN|安全策略|权限",
        flags=re.IGNORECASE,
    ),
    ("Sketch", "sketch"): re.compile(
        r"UI|UX|交互|界面|视觉设计|原型|Figma|Photoshop|设计工具",
        flags=re.IGNORECASE,
    ),
    ("Apache Storm", "storm"): re.compile(
        r"Apache\s+Storm|流处理|实时计算|大数据|Kafka|Flink|Spark",
        flags=re.IGNORECASE,
    ),
}
LLM_AGENT_CONTEXT = re.compile(
    r"AI\s*Agent|Agent(?:开发|工程|框架|平台|应用|工作流|编排|工具)|"
    r"大模型|大语言模型|LLM|RAG|AIGC|生成式|LangChain|LangGraph|Dify|Coze|"
    r"CrewAI|AutoGen|Function\s*Calling|函数调用|工具调用|提示词|Prompt|向量数据库|知识库",
    flags=re.IGNORECASE,
)
NON_LLM_AGENT_CONTEXT = re.compile(
    r"游戏|NPC|非玩家角色|行为树|博弈|仿生|群体智能|多智能体强化学习|强化学习智能体|"
    r"user[- ]?agent|browser[- ]?agent",
    flags=re.IGNORECASE,
)
NEGATED_REQUIREMENT_CONTEXT = re.compile(
    r"(?:不要求|无需|不需要|无须|不强制|可不会|不作要求|不做要求)[^，。；;\n]{0,18}$"
)
STRONG_REQUIREMENT_CONTEXT = re.compile(
    r"掌握|熟练|精通|熟悉|具备|要求|负责|开发|使用|应用|经验|能力|优先|能够|理解|了解|"
    r"proficient|experience|required|preferred|familiar",
    flags=re.IGNORECASE,
)
AWARENESS_CONTEXT = re.compile(
    r"了解|接触过|有一定认知|加分项|优先考虑|preferred|nice\s+to\s+have",
    flags=re.IGNORECASE,
)
TECH_HINTS = re.compile(
    r"人工智能|算法|大模型|机器学习|深度学习|数据|开发|架构|运维|测试|云计算|云原生|"
    r"AI|LLM|RAG|Agent|Python|Java|C\+\+|SQL|模型|智能体",
    flags=re.IGNORECASE,
)
LLM_TITLE_HINTS = re.compile(
    r"大模型|LLM|RAG|Agent|智能体|AIGC|生成式|机器学习|深度学习|NLP|自然语言|"
    r"计算机视觉|机器视觉|图像算法|算法|人工智能|AI|数据科学家|数据挖掘|知识图谱|"
    r"推荐|搜索|机器人",
    flags=re.IGNORECASE,
)


def clean_description(value: Any) -> str:
    result = text(value)
    result = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", result)
    result = re.sub(r"[\r\n\t]+", " ", result)
    return re.sub(r"\s+", " ", result).strip()


def float_value(value: Any) -> Optional[float]:
    match = re.search(r"\d+(?:\.\d+)?", text(value).replace(",", ""))
    if not match:
        return None
    number = float(match.group())
    return None if math.isnan(number) else number


class SkillMatcher:
    def __init__(self, data: Dict[str, Any]) -> None:
        self.definitions: Dict[str, Dict[str, Any]] = data.get("skills", {})
        self.skill_implications: Dict[str, List[str]] = data.get("skill_implications", {})
        synonyms: Dict[str, List[str]] = data.get("skill_synonyms", {})
        semantic_only_aliases = {
            (str(canonical), text(alias).casefold())
            for canonical, values in data.get("skill_semantic_only_aliases", {}).items()
            for alias in values
        }
        alias_map: Dict[str, str] = {}
        aliases: List[Tuple[str, str, bool]] = []
        case_sensitive_aliases: List[Tuple[str, str]] = []
        candidate_aliases: List[Tuple[str, str, bool]] = []
        candidate_case_sensitive_aliases: List[Tuple[str, str]] = []

        # 显式同义词优先，避免 K8s 与 Kubernetes 同时成为两个标准技能。
        for canonical, values in synonyms.items():
            if canonical not in self.definitions:
                continue
            if not self.definitions[canonical].get("direct_match_enabled", True):
                continue
            for alias in [canonical] + list(values):
                raw_alias = text(alias)
                if (canonical, raw_alias.casefold()) in semantic_only_aliases:
                    continue
                if raw_alias in CASE_SENSITIVE_SKILL_ALIASES:
                    case_sensitive_aliases.append((raw_alias, canonical))
                    continue
                normalized = raw_alias.lower()
                if not normalized or normalized in AMBIGUOUS_SHORT_ALIASES:
                    continue
                alias_map.setdefault(normalized, canonical)
        for canonical in self.definitions:
            if not self.definitions[canonical].get("direct_match_enabled", True):
                continue
            if canonical in CASE_SENSITIVE_SKILL_ALIASES:
                case_sensitive_aliases.append((canonical, canonical))
                continue
            normalized = canonical.lower()
            if normalized not in AMBIGUOUS_SHORT_ALIASES:
                alias_map.setdefault(normalized, canonical)
            for alias in CONTEXTUAL_SKILL_ALIASES.get(canonical, []):
                normalized_alias = text(alias).lower()
                if normalized_alias:
                    alias_map.setdefault(normalized_alias, canonical)

        # B级/候选技能不能从运行时静默消失。它们不进入关键词最终输出，
        # 但保留为后续Embedding或LLM证据复核的候选。
        for canonical, definition in self.definitions.items():
            if definition.get("direct_match_enabled", True):
                continue
            for alias in [canonical, *list(synonyms.get(canonical, []))]:
                raw_alias = text(alias)
                normalized = raw_alias.lower()
                if not normalized:
                    continue
                if (
                    raw_alias in CASE_SENSITIVE_SKILL_ALIASES
                    or (
                        normalized in AMBIGUOUS_SHORT_ALIASES
                        and raw_alias in {"C", "R", "Go", "CV", "AI", "TF"}
                    )
                ):
                    candidate_case_sensitive_aliases.append(
                        (raw_alias, canonical)
                    )
                    continue
                if normalized in AMBIGUOUS_SHORT_ALIASES:
                    continue
                candidate_aliases.append((
                    normalized,
                    canonical,
                    bool(re.fullmatch(r"[a-z0-9+#.\-]+", normalized)),
                ))

        for alias, canonical in alias_map.items():
            ascii_word = bool(re.fullmatch(r"[a-z0-9+#.\-]+", alias))
            aliases.append((alias, canonical, ascii_word))
        aliases.sort(key=lambda item: (-len(item[0]), item[0]))
        self.aliases = aliases
        self.case_sensitive_aliases = sorted(
            set(case_sensitive_aliases), key=lambda item: (-len(item[0]), item[0])
        )
        self.candidate_aliases = sorted(
            set(candidate_aliases),
            key=lambda item: (-len(item[0]), item[0], item[1]),
        )
        self.candidate_case_sensitive_aliases = sorted(
            set(candidate_case_sensitive_aliases),
            key=lambda item: (-len(item[0]), item[0], item[1]),
        )
        self.skill_ids = {
            name: stable_id("SKILL", name, width=10)
            for name in sorted(self.definitions)
        }

    def match(self, source: str) -> List[Dict[str, Any]]:
        lower = source.lower()
        found: Dict[str, Tuple[int, str]] = {}
        inferred_from: Dict[str, str] = {}
        for alias, canonical in self.case_sensitive_aliases:
            match = re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", source)
            if (
                match
                and self._context_guard_allows(canonical, alias, source, match.start(), match.end())
                and not self._is_negated(source, match.start())
            ):
                found.setdefault(canonical, (match.start(), match.group()))
        for alias, canonical, ascii_word in self.aliases:
            start = 0
            while True:
                index = lower.find(alias, start)
                if index < 0:
                    break
                end = index + len(alias)
                if ascii_word:
                    before = lower[index - 1] if index else ""
                    after = lower[end] if end < len(lower) else ""
                    # 中文字符的 ``isalnum()`` 也为 True；这里只应阻止英文标识符
                    # 内部的误命中，例如 services 中的 es，而不能阻止“使用K8s”。
                    if (before and re.fullmatch(r"[a-z0-9]", before)) or (
                        after and re.fullmatch(r"[a-z0-9]", after)
                    ):
                        start = index + 1
                        continue
                if canonical == "Agent" and not self._is_llm_agent_context(source, index, end):
                    start = index + 1
                    continue
                if not self._context_guard_allows(canonical, alias, source, index, end):
                    start = index + 1
                    continue
                if self._is_negated(source, index):
                    start = index + 1
                    continue
                previous = found.get(canonical)
                if previous is None or index < previous[0]:
                    found[canonical] = (index, source[index:end])
                break
        # 保留大小写明确的 Go 技能，但不匹配普通英文 go。
        go_match = re.search(r"(?<![A-Za-z0-9])Go(?![A-Za-z0-9])", source)
        if go_match and "Go" in self.definitions:
            found.setdefault("Go", (go_match.start(), go_match.group()))

        # 层级推断只使用字典中显式声明的关系，例如 MySQL -> SQL；不做开放式联想。
        for matched_name in list(found):
            for implied_name in self.skill_implications.get(matched_name, []):
                if implied_name in self.definitions and implied_name not in found:
                    found[implied_name] = found[matched_name]
                    inferred_from[implied_name] = matched_name

        rows = []
        for canonical, (index, matched_alias) in sorted(found.items(), key=lambda item: item[1][0]):
            definition = self.definitions[canonical]
            start = max(index - 90, 0)
            end = min(index + len(matched_alias) + 90, len(source))
            local_context = source[max(0, index - 55):min(len(source), index + len(matched_alias) + 55)]
            awareness = bool(AWARENESS_CONTEXT.search(local_context))
            required = bool(STRONG_REQUIREMENT_CONTEXT.search(local_context))
            inferred = canonical in inferred_from
            rows.append({
                "raw_skill": matched_alias,
                "skill_id": self.skill_ids[canonical],
                "standard_name": canonical,
                "category": definition.get("category"),
                "parent_skill": definition.get("layer"),
                "skill_type": definition.get("skill_type", "technology"),
                "include_in_core_evaluation": definition.get("include_in_core_evaluation", True),
                "skill_level": None,
                "source_type": "inferred" if inferred else ("awareness" if awareness else "required"),
                "inferred_from": inferred_from.get(canonical),
                "evidence": source[start:end].strip(),
                "confidence": 0.78 if inferred else (0.70 if awareness else (0.90 if required else 0.82)),
                "is_pending": False,
            })
        return rows

    def match_candidate_only(self, source: str) -> List[Dict[str, Any]]:
        """Find literal B-level skills without publishing them as final skills."""

        lower = source.lower()
        found: Dict[str, Tuple[int, str]] = {}
        for alias, canonical in self.candidate_case_sensitive_aliases:
            match = re.search(
                rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])",
                source,
            )
            if (
                match
                and self._context_guard_allows(
                    canonical, alias, source, match.start(), match.end()
                )
                and not self._is_negated(source, match.start())
            ):
                found.setdefault(canonical, (match.start(), match.group()))
        for alias, canonical, ascii_word in self.candidate_aliases:
            start = 0
            while True:
                index = lower.find(alias, start)
                if index < 0:
                    break
                end = index + len(alias)
                if ascii_word:
                    before = lower[index - 1] if index else ""
                    after = lower[end] if end < len(lower) else ""
                    if (before and re.fullmatch(r"[a-z0-9]", before)) or (
                        after and re.fullmatch(r"[a-z0-9]", after)
                    ):
                        start = index + 1
                        continue
                if canonical == "Agent" and not self._is_llm_agent_context(
                    source, index, end
                ):
                    start = index + 1
                    continue
                if not self._context_guard_allows(
                    canonical, alias, source, index, end
                ):
                    start = index + 1
                    continue
                if self._is_negated(source, index):
                    start = index + 1
                    continue
                found.setdefault(canonical, (index, source[index:end]))
                break
        result = []
        for canonical, (index, raw_skill) in sorted(
            found.items(), key=lambda item: item[1][0]
        ):
            start = max(0, index - 90)
            end = min(len(source), index + len(raw_skill) + 90)
            result.append({
                "raw_skill": raw_skill,
                "standard_name": canonical,
                "evidence": source[start:end].strip(),
                "confidence": 0.68,
                "candidate_only": True,
                "required_review_layer": "embedding_or_llm",
                "direct_match_enabled": False,
            })
        return result

    @staticmethod
    def _is_negated(source: str, start: int) -> bool:
        before = source[max(0, start - 35):start]
        return bool(NEGATED_REQUIREMENT_CONTEXT.search(before))

    @staticmethod
    def _context_guard_allows(
        canonical: str,
        alias: str,
        source: str,
        start: int,
        end: int,
    ) -> bool:
        guard = CONTEXT_GUARDED_SKILL_ALIASES.get((canonical, alias.casefold()))
        if guard is None:
            return True
        window = source[max(0, start - 80):min(len(source), end + 80)]
        return bool(guard.search(window))

    @staticmethod
    def _is_llm_agent_context(source: str, start: int, end: int) -> bool:
        """仅保留大模型应用语境中的 Agent/智能体命中。

        规则使用命中点附近的文本，不依赖未来年度统计，也不调用大模型。负向词只在
        缺少任何 LLM/应用开发信号时生效，因此“LLM 多智能体研究”仍会被保留。
        """
        window = source[max(0, start - 260):min(len(source), end + 260)]
        if not LLM_AGENT_CONTEXT.search(window):
            return False
        if NON_LLM_AGENT_CONTEXT.search(window) and not re.search(
            r"大模型|大语言模型|LLM|RAG|LangChain|LangGraph|Dify|Coze|CrewAI|AutoGen|"
            r"Function\s*Calling|函数调用|工具调用",
            window,
            flags=re.IGNORECASE,
        ):
            return False
        return True


def position_family(raw_title: str, standard_name: str, data: Dict[str, Any]) -> str:
    standard_family = data.get("position_family_by_standard", {}).get(standard_name)
    if standard_family:
        return str(standard_family)
    source = f"{raw_title} {standard_name}".lower()
    for family, keywords in data.get("position_type_map", {}).items():
        if any(text(keyword).lower() in source for keyword in keywords):
            return family
    return "其他"


def extraction_assessment(
    raw_title: str,
    description: str,
    company: str,
    job_match: Dict[str, Any],
    skills: Sequence[Dict[str, Any]],
    duties: Sequence[Dict[str, Any]],
    scenarios: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """计算可解释的字段置信度，并区分“观察池”和“真正调用LLM”。"""
    missing_core = not company or not raw_title or not description
    tech_related = bool(TECH_HINTS.search(f"{raw_title} {description}"))
    focused_ai_title = bool(LLM_TITLE_HINTS.search(raw_title))
    skill_count = len(skills)
    duty_count = len(duties)

    if skill_count >= 3:
        skill_confidence = 0.92
    elif skill_count == 2:
        skill_confidence = 0.88
    elif skill_count == 1:
        skill_confidence = 0.76
    elif tech_related:
        skill_confidence = 0.30
    else:
        # 非技术岗位没有标准技术技能并不等于抽取失败。
        skill_confidence = 0.72

    if duty_count >= 2:
        duty_confidence = 0.86
    elif duty_count == 1:
        duty_confidence = 0.74
    elif len(description) >= 120:
        duty_confidence = 0.45
    else:
        duty_confidence = 0.65

    if missing_core:
        quality_confidence = 0.10
    elif len(description) < 50:
        quality_confidence = 0.55
    elif len(description) < 120:
        quality_confidence = 0.75
    else:
        quality_confidence = 0.90
    scenario_confidence = 0.82 if scenarios else 0.70

    components = {
        "job": round(float(job_match["confidence"]), 4),
        "skill": skill_confidence,
        "responsibility": duty_confidence,
        "scenario": scenario_confidence,
        "data_quality": quality_confidence,
    }
    score = round(
        components["job"] * 0.30
        + components["skill"] * 0.35
        + components["responsibility"] * 0.15
        + components["scenario"] * 0.05
        + components["data_quality"] * 0.15,
        4,
    )

    review_flags: List[str] = []
    if job_match["pending"]:
        review_flags.append("岗位未命中字典")
    if not skills and tech_related:
        review_flags.append("技术相关JD未抽取到技能")
    if len(description) >= 80 and not duties:
        review_flags.append("未抽取到标准职责")

    priority = 0
    trigger_reasons: List[str] = []
    if not missing_core:
        if focused_ai_title and job_match["pending"] and not skills:
            priority = 3
            trigger_reasons.append("AI核心岗位的岗位与技能均不确定")
        elif focused_ai_title and not skills and len(description) >= 80:
            priority = 3
            trigger_reasons.append("AI核心岗位未抽取到技能")
        elif focused_ai_title and (
            job_match["pending"] or not skills or (not duties and len(description) >= 120)
        ):
            priority = 2
            trigger_reasons.append("AI核心岗位存在结构化缺口")
        elif review_flags:
            # 一级只进入统计观察池，由跨JD频次和字典候选流程处理，不逐条调用LLM。
            priority = 1

    return {
        "score": score,
        "components": components,
        "review_priority": priority,
        "review_flags": review_flags,
        "llm_trigger_reasons": trigger_reasons,
        "llm_review_required": priority >= 2,
        "focused_ai_title": focused_ai_title,
    }


def source_files(input_dir: Path, years: Set[int]) -> List[Tuple[int, Path]]:
    assert_allowed_path(input_dir, "跨年开发语料预处理")
    files = []
    for path in input_dir.glob("*.csv"):
        assert_allowed_path(path, "跨年开发语料预处理")
        match = re.search(r"20(?:2[0-6])", path.name)
        if not match:
            continue
        year = int(match.group())
        if year in years:
            files.append((year, path))
    return sorted(files)


def iter_rows(path: Path) -> Iterator[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            yield {str(key or ""): value for key, value in row.items() if key}


def record_hash(year: int, company: str, raw_title: str, description: str) -> str:
    value = f"{year}|{company}|{raw_title}|{description}"
    return hashlib.sha1(value.encode("utf-8")).hexdigest().upper()


def normalize_record(
    row: Dict[str, str],
    year: int,
    position_matcher: PositionMatcher,
    position_data: Dict[str, Any],
    skill_matcher: SkillMatcher,
    responsibilities: Sequence[Tuple[str, str, List[str]]],
    scenarios: Sequence[Tuple[str, str, List[str]]],
    digest: str,
) -> Dict[str, Any]:
    raw_title = text(row.get("招聘岗位"))
    company = text(row.get("企业名称"))
    description = clean_description(row.get("职位描述"))
    job_match = position_matcher.match(raw_title, "")
    skills = skill_matcher.match(description)
    skill_candidate_only_matches = skill_matcher.match_candidate_only(
        description
    )
    skill_route = route_skill_extraction(
        raw_title=raw_title,
        jd_text=description,
        keyword_count=len(skills),
        candidate_only_count=len(skill_candidate_only_matches),
    )
    duty_matches = match_taxonomy(description, responsibilities, limit=12)
    scenario_source = " ".join([text(row.get("人工智能关键词")), raw_title, description])
    scenario_matches = match_taxonomy(scenario_source, scenarios, limit=5)
    duties = [{
        "raw_responsibility": item["matched_alias"],
        "responsibility_id": item["id"],
        "standard_name": item["name"],
        "evidence": item["evidence"],
        "confidence": 0.76,
        "is_pending": False,
    } for item in duty_matches]
    normalized_scenarios = [{
        "raw_scenario": item["matched_alias"],
        "scenario_id": item["id"],
        "standard_name": item["name"],
        "evidence": item["evidence"],
        "confidence": 0.74,
        "is_pending": False,
    } for item in scenario_matches]
    family = position_family(raw_title, job_match["name"], position_data)
    quality = []
    if len(description) < 50:
        quality.append("short_jd")
    if not company or not raw_title or not description:
        quality.append("missing_core_field")
    if job_match["pending"]:
        quality.append("pending_job")
    if not skills:
        quality.append("no_skill")
    assessment = extraction_assessment(
        raw_title, description, company, job_match, skills, duties, normalized_scenarios
    )

    salary_min = float_value(row.get("最低月薪"))
    salary_max = float_value(row.get("最高月薪"))
    return {
        "jd_id": f"JD{year}_{digest[:14]}",
        "source_record_hash": digest,
        "year": year,
        "raw_job_title": raw_title,
        "company": company or None,
        "city": text(row.get("工作城市")) or None,
        "district": text(row.get("工作区域")) or None,
        "industry": text(row.get("招聘类别")) or None,
        "position_type": family,
        "standard_job_id": stable_id("JOB", job_match["name"], width=10),
        "standard_job_name": job_match["name"],
        "job_family": family,
        "job_normalization_confidence": job_match["confidence"],
        "job_normalization_method": job_match["method"],
        "job_is_pending": job_match["pending"],
        "normalized_education": normalize_education(text(row.get("学历要求"))),
        "normalized_experience": normalize_experience(text(row.get("要求经验"))),
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_average": (salary_min + salary_max) / 2 if salary_min is not None and salary_max is not None else salary_min or salary_max,
        "recruitment_count": float_value(row.get("招聘人数")),
        "source_platform": text(row.get("来源")) or None,
        "data_quality": quality,
        "cleaned_description": description,
        "normalized_skills": skills,
        "unique_skill_ids": sorted({item["skill_id"] for item in skills}),
        "unique_skill_names": [item["standard_name"] for item in skills],
        "skill_candidate_only_matches": skill_candidate_only_matches,
        "unique_skill_candidate_names": sorted({
            item["standard_name"] for item in skill_candidate_only_matches
        }),
        "skill_extraction_route": skill_route,
        "normalized_responsibilities": duties,
        "unique_responsibility_ids": sorted({item["responsibility_id"] for item in duties}),
        "unique_responsibility_names": [item["standard_name"] for item in duties],
        "normalized_scenarios": normalized_scenarios,
        "unique_scenario_ids": sorted({item["scenario_id"] for item in normalized_scenarios}),
        "unique_scenario_names": [item["standard_name"] for item in normalized_scenarios],
        "extraction_confidence": assessment["score"],
        "confidence_components": assessment["components"],
        "review_priority": assessment["review_priority"],
        "review_flags": assessment["review_flags"],
        "llm_review_required": assessment["llm_review_required"],
        "llm_review_reasons": assessment["llm_trigger_reasons"],
        "focused_ai_title": assessment["focused_ai_title"],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="准备2020—2026规则优先跨年归一化数据")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--position-dict", default=str(DEFAULT_POSITION_DICT))
    parser.add_argument("--skill-dict", default=str(DEFAULT_SKILL_DICT))
    parser.add_argument("--responsibility-dict", default=str(DEFAULT_RESPONSIBILITY_DICT))
    parser.add_argument("--scenario-dict", default=str(DEFAULT_SCENARIO_DICT))
    parser.add_argument(
        "--dictionary-version",
        help=(
            "可选：通过data/dictionaries/registry.json统一选择四类字典版本；"
            "提供后覆盖四个单独字典路径参数"
        ),
    )
    parser.add_argument(
        "--dictionary-dir",
        help=(
            "可选：直接指定包含四个*.reviewed.json的候选字典目录；"
            "用于尚未登记到registry的候选版本"
        ),
    )
    parser.add_argument("--years", nargs="*", type=int, default=list(range(2020, 2027)))
    parser.add_argument("--limit", type=int, default=0, help="全局最多处理多少条；0表示不限制")
    parser.add_argument(
        "--limit-per-year", type=int, default=0,
        help="每个年度最多输出多少条；适合均衡跨年抽样，0表示不限制",
    )
    parser.add_argument(
        "--offset-per-year", type=int, default=0,
        help="每个年度跳过多少条去重后的记录；用于构造互不重叠的迭代批次",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "normalized_jds_2020_2026.jsonl"
    low_confidence_path = output_dir / "low_confidence_records.jsonl"
    if args.dictionary_version:
        selected_paths = dictionary_paths(args.dictionary_version)
        position_dict_path = selected_paths["position"]
        skill_dict_path = selected_paths["skill"]
        responsibility_dict_path = selected_paths["responsibility"]
        scenario_dict_path = selected_paths["scenario"]
    elif args.dictionary_dir:
        selected_dir = Path(args.dictionary_dir)
        position_dict_path = selected_dir / "position_dict.reviewed.json"
        skill_dict_path = selected_dir / "skill_dict.reviewed.json"
        responsibility_dict_path = (
            selected_dir / "responsibility_dict.reviewed.json"
        )
        scenario_dict_path = selected_dir / "scenario_dict.reviewed.json"
    else:
        position_dict_path = Path(args.position_dict)
        skill_dict_path = Path(args.skill_dict)
        responsibility_dict_path = Path(args.responsibility_dict)
        scenario_dict_path = Path(args.scenario_dict)
    position_data = load_json(position_dict_path)
    skill_data = load_json(skill_dict_path)
    position_matcher = PositionMatcher(position_data)
    skill_matcher = SkillMatcher(skill_data)
    responsibility_data = load_json(responsibility_dict_path)
    scenario_data = load_json(scenario_dict_path)
    responsibilities = [short_patterns(item, "responsibility_id") for item in responsibility_data.get("responsibility_taxonomy", [])]
    scenarios = [short_patterns(item, "scenario_id") for item in scenario_data.get("scenario_dictionary", [])]
    sources = source_files(Path(args.input_dir), set(args.years))
    provenance = source_manifest(
        [path for _, path in sources],
        f"{min(args.years)}—{max(args.years)}业务JD归一化",
    )
    (output_dir / "source_manifest.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    seen: Set[str] = set()
    stats: Counter[str] = Counter()
    year_counts: Counter[int] = Counter()
    unique_seen_by_year: Counter[int] = Counter()
    low_reason_counts: Counter[str] = Counter()
    priority_counts: Counter[int] = Counter()
    skill_route_counts: Counter[str] = Counter()
    with output_path.open("w", encoding="utf-8", newline="\n") as output, low_confidence_path.open("w", encoding="utf-8", newline="\n") as low:
        stop = False
        for year, path in sources:
            if args.limit_per_year and year_counts[year] >= args.limit_per_year:
                continue
            for row in iter_rows(path):
                stats["source_rows"] += 1
                description = clean_description(row.get("职位描述"))
                digest = record_hash(year, text(row.get("企业名称")), text(row.get("招聘岗位")), description)
                if digest in seen:
                    stats["exact_duplicates_removed"] += 1
                    continue
                seen.add(digest)
                unique_seen_by_year[year] += 1
                if unique_seen_by_year[year] <= args.offset_per_year:
                    stats["offset_rows_skipped"] += 1
                    continue
                record = normalize_record(
                    row, year, position_matcher, position_data, skill_matcher,
                    responsibilities, scenarios, digest,
                )
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                stats["output_rows"] += 1
                year_counts[year] += 1
                stats["skilled_rows"] += bool(record["unique_skill_ids"])
                stats["responsibility_covered_rows"] += bool(record["unique_responsibility_ids"])
                stats["scenario_covered_rows"] += bool(record["unique_scenario_ids"])
                stats["skill_occurrences"] += len(record["unique_skill_ids"])
                stats["skill_candidate_only_occurrences"] += len(
                    record["unique_skill_candidate_names"]
                )
                route = record["skill_extraction_route"]
                skill_route_counts[route["stage"]] += 1
                stats["embedding_queue_rows"] += bool(route["run_embedding"])
                stats["flash_queue_rows"] += bool(route["run_flash"])
                stats["pro_queue_rows"] += bool(route["run_pro"])
                stats["responsibility_occurrences"] += len(record["unique_responsibility_ids"])
                stats["scenario_occurrences"] += len(record["unique_scenario_ids"])
                stats["pending_job_rows"] += bool(record["job_is_pending"])
                priority_counts[record["review_priority"]] += 1
                stats["review_pool_rows"] += bool(record["review_flags"])
                if record["review_flags"]:
                    low.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                if record["llm_review_required"]:
                    stats["llm_review_rows"] += 1
                    low_reason_counts.update(record["llm_review_reasons"])
                if args.limit and stats["output_rows"] >= args.limit:
                    stop = True
                    break
                if args.limit_per_year and year_counts[year] >= args.limit_per_year:
                    break
            if stop:
                break

    report = {
        "input_dir": str(Path(args.input_dir).resolve()),
        "source_manifest_file": str((output_dir / "source_manifest.json").resolve()),
        "source_count": len(provenance["sources"]),
        "output_file": str(output_path.resolve()),
        "years_requested": sorted(set(args.years)),
        "global_output_limit": args.limit,
        "per_year_output_limit": args.limit_per_year,
        "per_year_offset": args.offset_per_year,
        "dictionary_sources": {
            "requested_version_or_alias": (
                args.dictionary_version
                or args.dictionary_dir
                or "individual_paths/default_production"
            ),
            "position": str(position_dict_path.resolve()),
            "skill": str(skill_dict_path.resolve()),
            "responsibility": str(responsibility_dict_path.resolve()),
            "scenario": str(scenario_dict_path.resolve()),
        },
        "year_counts": dict(sorted(year_counts.items())),
        **dict(stats),
        "llm_review_reason_counts": dict(low_reason_counts),
        "review_priority_counts": dict(sorted(priority_counts.items())),
        "skill_extraction_route_counts": dict(skill_route_counts),
        "llm_review_rate": round(stats["llm_review_rows"] / stats["output_rows"], 6) if stats["output_rows"] else 0.0,
        "coverage_rates": {
            "skill": round(stats["skilled_rows"] / stats["output_rows"], 6) if stats["output_rows"] else 0.0,
            "responsibility": round(stats["responsibility_covered_rows"] / stats["output_rows"], 6) if stats["output_rows"] else 0.0,
            "scenario": round(stats["scenario_covered_rows"] / stats["output_rows"], 6) if stats["output_rows"] else 0.0,
        },
        "average_matches_per_jd": {
            "skill": round(stats["skill_occurrences"] / stats["output_rows"], 4) if stats["output_rows"] else 0.0,
            "responsibility": round(stats["responsibility_occurrences"] / stats["output_rows"], 4) if stats["output_rows"] else 0.0,
            "scenario": round(stats["scenario_occurrences"] / stats["output_rows"], 4) if stats["output_rows"] else 0.0,
        },
        "dedupe_key": "year + company + raw_job_title + cleaned_description",
        "cross_year_company_title_deduplication": False,
        "llm_called": False,
    }
    (output_dir / "data_quality_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
