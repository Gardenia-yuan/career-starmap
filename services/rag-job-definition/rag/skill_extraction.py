"""离线规则技能抽取：仅供模型不可用时的保底路径使用。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Sequence

try:
    import jieba
except ImportError:
    class _FallbackJieba:
        @staticmethod
        def add_word(_word: str) -> None:
            return None

        @staticmethod
        def lcut(text: str) -> list[str]:
            return re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9+.#-]*", text)

    jieba = _FallbackJieba()

from .config import SKILL_PATTERNS
from .models import JobRecord


REQUIREMENT_CUES = (
    "任职资格", "任职要求", "岗位要求", "职位要求", "技能要求", "能力要求",
    "熟悉", "精通", "掌握", "具备", "能够", "经验", "优先", "必备",
)
SKILL_SECTION_CUES = ("技能", "技术栈", "任职", "资格", "加分", "能力要求", "岗位要求")
NON_SKILL_SECTION_CUES = ("岗位职责", "工作职责", "工作内容", "福利", "薪资", "公司介绍")
ENGLISH_TERM = re.compile(r"\b[A-Za-z][A-Za-z0-9+.#-]{1,}\b")
CHINESE_TECH_TERM = re.compile(
    r"[\u4e00-\u9fff]{2,12}(?:框架|数据库|模型|算法|平台|引擎|架构|开发|编程|系统|技术|工具|服务)"
    )
DYNAMIC_STOP_WORDS = {
    "and", "the", "for", "with", "from", "that", "this", "have", "has", "years",
    "work", "skill",
    }

# 把受控中文词加入分词器，避免“学习”之类短词以子串方式误命中“机器学习”。
for _aliases in SKILL_PATTERNS.values():
    for _alias in _aliases:
        if re.search(r"[\u4e00-\u9fff]", _alias):
            jieba.add_word(_alias)


@dataclass
class SkillMention:
    """一个技能在单条 JD 中的命中信息（仅内部使用）。"""

    snippets: list[str] = field(default_factory=list)
    companies: list[str] = field(default_factory=list)
    required: bool = False


def normalise_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def contains_term(text: str, term: str) -> bool:
    """英文按词边界匹配，中文按子串匹配，降低 ``git``/``digit`` 误命中。"""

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
    """将动态候选映射回受控技能节点；未覆盖时返回 None。"""

    for canonical, aliases in SKILL_PATTERNS.items():
        if term.lower() == canonical.lower() or any(term.lower() == alias.lower() for alias in aliases):
            return canonical
    return None


@lru_cache(maxsize=50_000)
def _extract_skills_cached(
    title: str, 
    description: str,
    company: str,
) -> tuple[tuple[str, tuple[str, ...], bool], ...]:
    """纯函数缓存层：分词和词表扫描只为同一 JD 执行一次。"""

    text = f"岗位：{title}\n职位描述：{description}"
    mentions: dict[str, SkillMention] = {}

    def add(skill: str, term: str) -> None:
        mention = mentions.setdefault(normalise_text(skill), SkillMention())
        snippet = "..." + text_snippet(text, term) + "..."
        if snippet not in mention.snippets:
            mention.snippets.append(snippet)
            mention.companies.append(company)
        mention.required = mention.required or is_requirement_context(text, term)

    # 中文用精确分词 token 匹配；英文/符号术语保留边界正则，规避子串误报。
    for skill, aliases in SKILL_PATTERNS.items():
        for alias in aliases:
            is_chinese = re.search(r"[\u4e00-\u9fff]", alias) is not None
            if is_chinese:
                matched = alias in text  # 直接用子串匹配，解决 Jieba 切碎问题
            else:
                matched = contains_term(text, alias)
            if matched:
                add(skill, alias)
                break

    # 词表外候选只从岗位要求语境中获取。Java 不再被停用；若词表没有它仍可被保留。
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

    return tuple(
        (skill, tuple(mention.snippets), tuple(mention.companies), mention.required)
        for skill, mention in sorted(mentions.items())
    )


def extract_skills(record: JobRecord) -> dict[str, SkillMention]:
    """提取单条 JD 的技能；结果按标题和描述缓存，避免多轮 Prompt 重复计算。"""

    cached = _extract_skills_cached(record.title, record.description, record.company)
    return {
        skill: SkillMention(list(snippets), list(companies), required)
        for skill, snippets, companies, required in cached
    }


def canonical_skill_name(skill: str) -> str:
    """将 LLM 的“Python编程”等表述归一到图谱使用的技能节点。"""

    cleaned = normalise_text(skill)
    chinese_tokens = set(jieba.lcut(cleaned))
    for canonical, aliases in SKILL_PATTERNS.items():
        if cleaned.lower() == canonical.lower() or any(
            alias in chinese_tokens if re.search(r"[\u4e00-\u9fff]", alias) else contains_term(cleaned, alias)
            for alias in aliases
        ):
            return canonical
    return cleaned


def content_tokens(text: str) -> set[str]:
    english = {token.lower() for token in ENGLISH_TERM.findall(text)}
    chinese = {token for token in jieba.lcut(text) if len(token) >= 2 and token not in REQUIREMENT_CUES}
    # Keep the verifier usable when jieba is intentionally absent from the
    # lightweight integration environment.  Character bigrams also make a
    # short Chinese paraphrase robust to punctuation or an inserted term such
    # as ``RAG`` without accepting unrelated claims.
    bigrams = {
        run[index : index + 2]
        for run in re.findall(r"[\u4e00-\u9fff]{2,}", text)
        for index in range(len(run) - 1)
    }
    return english | chinese | bigrams


def snippet_matches_source(snippet: str, source: str, threshold: float = 0.40) -> bool:
    """按片段 token 在原文中的覆盖率校验，允许模型做轻微压缩或标点改写。"""
    
    snippet = normalise_text(snippet)
    source = normalise_text(source)
    if not snippet or not source:
        return False
    if snippet in source:
        return True
    snippet_tokens = content_tokens(snippet)
    if not snippet_tokens:
        return False
    return len(snippet_tokens & content_tokens(source)) / len(snippet_tokens) >= threshold


def cross_company_consistency(snippets: Sequence[str], companies: Sequence[str]) -> float:
    """以技术语义词的 Jaccard 相似度近似跨公司表述一致性，取值 0–1。"""

    pair_list = []
    for text, comp in zip(snippets, companies):
        if text.strip():  # 过滤空白字符串
            token_set = content_tokens(text)
            pair_list.append((token_set, comp))

    if len(pair_list) < 2:
        return 0.0
    scores = []
    for index_1, (left, company_left) in enumerate(pair_list):
        for index_2, (right, company_right) in enumerate(pair_list[index_1 + 1 :]):
            if company_left and company_right and company_left == company_right:
                continue
            union = left | right
            scores.append(len(left & right) / len(union) if union else 0.0)
    return round(sum(scores) / len(scores), 3) if scores else 0.0
