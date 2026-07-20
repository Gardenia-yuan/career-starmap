"""离线规则技能抽取：仅供模型不可用时的保底路径使用。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Sequence

import jieba

from .config import SKILL_PATTERNS
from .models import JobRecord


REQUIREMENT_CUES = (
    "任职资格", "任职要求", "岗位要求", "职位要求", "技能要求", "能力要求",
    "熟悉", "精通", "掌握", "具备", "能够", "经验", "优先", "必备",
)
SKILL_SECTION_CUES = ("技能", "技术栈", "任职", "资格", "加分", "能力要求", "岗位要求")
NON_SKILL_SECTION_CUES = ("岗位职责", "工作职责", "工作内容", "福利", "薪资", "公司介绍")
ENGLISH_TERM = re.compile(r"\b[A-Za-z][A-Za-z0-9+.#-]{1,}\b")
CHINESE_TECH_TERM = re.compile(r"[\u4e00-\u9fff]{2,12}(?:框架|数据库|模型|算法|平台|引擎|架构|开发|编程|系统|技术|工具|服务)")
DYNAMIC_STOP_WORDS = {"and", "the", "for", "with", "from", "that", "this", "have", "has", "years", "work", "skill"}

for _aliases in SKILL_PATTERNS.values():
    for _alias in _aliases:
        if re.search(r"[\u4e00-\u9fff]", _alias):
            jieba.add_word(_alias)


@dataclass
class SkillMention:
    snippets: list[str] = field(default_factory=list)
    required: bool = False


def normalise_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def contains_term(text: str, term: str) -> bool:
    if re.fullmatch(r"[A-Za-z0-9+.# -]+", term):
        return re.search(rf"(?<![A-Za-z0-9+.#-]){re.escape(term)}(?![A-Za-z0-9+.#-])", text, re.I) is not None
    return term.lower() in text.lower()


def text_snippet(text: str, term: str, width: int = 180) -> str:
    position = text.lower().find(term.lower())
    if position < 0:
        return normalise_text(text)[:width]
    return normalise_text(text[max(0, position - 70) : position + len(term) + 110])[:width]


def has_requirement_cue(text: str) -> bool:
    return any(cue in text for cue in REQUIREMENT_CUES) or re.search(r"有[^。；;\n]{0,12}经验", text) is not None


def is_requirement_context(text: str, term: str) -> bool:
    position = text.lower().find(term.lower())
    return position >= 0 and has_requirement_cue(text[max(0, position - 100) : position + len(term) + 40])


def known_skill_for_term(term: str) -> str | None:
    for canonical, aliases in SKILL_PATTERNS.items():
        if term.lower() == canonical.lower() or any(term.lower() == alias.lower() for alias in aliases):
            return canonical
    return None


@lru_cache(maxsize=50_000)
def _extract_skills_cached(title: str, description: str) -> tuple[tuple[str, tuple[str, ...], bool], ...]:
    text = f"岗位：{title}\n职位描述：{description}"
    chinese_tokens = set(jieba.lcut(text))
    mentions: dict[str, SkillMention] = {}

    def add(skill: str, term: str) -> None:
        mention = mentions.setdefault(normalise_text(skill), SkillMention())
        snippet = text_snippet(text, term)
        if snippet not in mention.snippets:
            mention.snippets.append(snippet)
        mention.required = mention.required or is_requirement_context(text, term)

    for skill, aliases in SKILL_PATTERNS.items():
        for alias in aliases:
            is_chinese = re.search(r"[\u4e00-\u9fff]", alias) is not None
            if (alias in chinese_tokens) if is_chinese else contains_term(text, alias):
                add(skill, alias)
                break

    in_skill_section = False
    for sentence in re.split(r"[。；;\n]", text):
        if any(cue in sentence for cue in NON_SKILL_SECTION_CUES):
            in_skill_section = False
        if any(cue in sentence for cue in SKILL_SECTION_CUES):
            in_skill_section = True
        if not (in_skill_section or has_requirement_cue(sentence)):
            continue
        for term in ENGLISH_TERM.findall(sentence):
            if term.lower() not in DYNAMIC_STOP_WORDS and len(term) >= 2 and known_skill_for_term(term) is None:
                add(term, term)
        for term in CHINESE_TECH_TERM.findall(sentence):
            if known_skill_for_term(term) is None:
                add(term, term)
    return tuple((skill, tuple(mention.snippets), mention.required) for skill, mention in sorted(mentions.items()))


def extract_skills(record: JobRecord) -> dict[str, SkillMention]:
    return {skill: SkillMention(list(snippets), required) for skill, snippets, required in _extract_skills_cached(record.title, record.description)}


def canonical_skill_name(skill: str) -> str:
    cleaned = normalise_text(skill)
    chinese_tokens = set(jieba.lcut(cleaned))
    for canonical, aliases in SKILL_PATTERNS.items():
        if cleaned.lower() == canonical.lower() or any(alias in chinese_tokens if re.search(r"[\u4e00-\u9fff]", alias) else contains_term(cleaned, alias) for alias in aliases):
            return canonical
    return cleaned


def content_tokens(text: str) -> set[str]:
    english = {token.lower() for token in _ENGLISH_TERM.findall(text)}
    chinese = {token for token in jieba.lcut(text) if len(token) >= 2 and token not in REQUIREMENT_CUES}
    return english | chinese


def cross_company_consistency(snippets: Sequence[str]) -> float:
    """以技术语义词的 Jaccard 相似度近似跨公司表述一致性，取值 0–1。"""
    token_sets = [content_tokens(text) for text in snippets if text]
    if len(token_sets) < 2:
        return 0.0
    scores = []
    for index, left in enumerate(token_sets):
        for right in token_sets[index + 1 :]:
            union = left | right
            scores.append(len(left & right) / len(union) if union else 0.0)
    return round(sum(scores) / len(scores), 3) if scores else 0.0
