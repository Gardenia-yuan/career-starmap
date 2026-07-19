"""岗位定义 RAG：对一次检索得到的 JD 直接做技能证据聚合。

用户输入可以是一段很长的岗位描述。流程固定为：
1. ``EvidenceStore.retrieve`` 使用混合检索召回 JobRecord；
2. ``generate_from_records`` 仅使用这批 JobRecord 识别技能、绑定证据和计算可信度。

第二步绝不按岗位名或技能做二次检索，避免长描述被关键词重排稀释。
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

import jieba

from .config import SKILL_PATTERNS
from .models import JobDefinition, JobRecord, SkillEvidence


REQUIREMENT_CUES = (
    "任职资格", "任职要求", "岗位要求", "职位要求", "技能要求", "能力要求",
    "熟悉", "精通", "掌握", "具备", "能够", "经验", "优先", "必备",
)
SKILL_SECTION_CUES = ("技能", "技术栈", "任职", "资格", "加分", "能力要求", "岗位要求")
NON_SKILL_SECTION_CUES = ("岗位职责", "工作职责", "工作内容", "福利", "薪资", "公司介绍")
_ENGLISH_TERM = re.compile(r"\b[A-Za-z][A-Za-z0-9+.#-]{1,}\b")
_CHINESE_TECH_TERM = re.compile(
    r"[\u4e00-\u9fff]{2,12}(?:框架|数据库|模型|算法|平台|引擎|架构|开发|编程|系统|技术|工具|服务)"
)
_DYNAMIC_STOP_WORDS = {
    "and", "the", "for", "with", "from", "that", "this", "have", "has", "years",
    "work", "skill",
}

# 把受控中文词加入分词器，避免“学习”之类短词以子串方式误命中“机器学习”。
for _aliases in SKILL_PATTERNS.values():
    for _alias in _aliases:
        if re.search(r"[\u4e00-\u9fff]", _alias):
            jieba.add_word(_alias)


@dataclass
class _SkillMention:
    """一个技能在单条 JD 中的命中信息（仅内部使用）。"""

    snippets: list[str] = field(default_factory=list)
    required: bool = False


def _normalise_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _contains_term(text: str, term: str) -> bool:
    """英文按词边界匹配，中文按子串匹配，降低 ``git``/``digit`` 误命中。"""
    if re.fullmatch(r"[A-Za-z0-9+.# -]+", term):
        return re.search(rf"(?<![A-Za-z0-9+.#-]){re.escape(term)}(?![A-Za-z0-9+.#-])", text, re.I) is not None
    return term.lower() in text.lower()


def _snippet(text: str, term: str, width: int = 180) -> str:
    position = text.lower().find(term.lower())
    if position < 0:
        return _normalise_text(text)[:width]
    return _normalise_text(text[max(0, position - 70) : position + len(term) + 110])[:width]


def _is_requirement_context(text: str, term: str) -> bool:
    position = text.lower().find(term.lower())
    if position < 0:
        return False
    window = text[max(0, position - 100) : position + len(term) + 40]
    return _has_requirement_cue(window)


def _has_requirement_cue(text: str) -> bool:
    return any(cue in text for cue in REQUIREMENT_CUES) or re.search(r"有[^。；;\n]{0,12}经验", text) is not None


def _known_skill_for_term(term: str) -> str | None:
    """将动态候选映射回受控技能节点；未覆盖时返回 None。"""
    for canonical, aliases in SKILL_PATTERNS.items():
        if term.lower() == canonical.lower() or any(term.lower() == alias.lower() for alias in aliases):
            return canonical
    return None


@lru_cache(maxsize=50_000)
def _extract_skills_cached(title: str, description: str) -> tuple[tuple[str, tuple[str, ...], bool], ...]:
    """纯函数缓存层：分词和词表扫描只为同一 JD 执行一次。"""
    text = f"岗位：{title}\n职位描述：{description}"
    chinese_tokens = set(jieba.lcut(text))
    mentions: dict[str, _SkillMention] = {}

    def add(skill: str, term: str) -> None:
        skill = _normalise_text(skill)
        if not skill:
            return
        mention = mentions.setdefault(skill, _SkillMention())
        excerpt = _snippet(text, term)
        if excerpt not in mention.snippets:
            mention.snippets.append(excerpt)
        mention.required = mention.required or _is_requirement_context(text, term)

    # 中文用精确分词 token 匹配；英文/符号术语保留边界正则，规避子串误报。
    for skill, aliases in SKILL_PATTERNS.items():
        for alias in aliases:
            is_chinese = re.search(r"[\u4e00-\u9fff]", alias) is not None
            matched = alias in chinese_tokens if is_chinese else _contains_term(text, alias)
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
        if not (in_skill_section or _has_requirement_cue(sentence)):
            continue
        for term in _ENGLISH_TERM.findall(sentence):
            normalised = term.lower()
            if normalised in _DYNAMIC_STOP_WORDS or len(normalised) < 2:
                continue
            if _known_skill_for_term(term) is None:
                add(term, term)
        for term in _CHINESE_TECH_TERM.findall(sentence):
            if _known_skill_for_term(term) is None:
                add(term, term)

    return tuple(
        (skill, tuple(mention.snippets), mention.required)
        for skill, mention in sorted(mentions.items())
    )


def _content_tokens(text: str) -> set[str]:
    english = {token.lower() for token in _ENGLISH_TERM.findall(text)}
    chinese = {token for token in jieba.lcut(text) if len(token) >= 2 and token not in REQUIREMENT_CUES}
    return english | chinese


def _cross_company_consistency(snippets: Sequence[str]) -> float:
    """以技术语义词的 Jaccard 相似度近似跨公司表述一致性，取值 0–1。"""
    token_sets = [_content_tokens(text) for text in snippets if text]
    if len(token_sets) < 2:
        return 0.0
    scores = []
    for index, left in enumerate(token_sets):
        for right in token_sets[index + 1 :]:
            union = left | right
            scores.append(len(left & right) / len(union) if union else 0.0)
    return round(sum(scores) / len(scores), 3) if scores else 0.0


class EvidenceStore:
    """岗位 JD 证据库；检索和后续证据聚合严格分离。"""

    def __init__(
        self,
        records: Iterable[JobRecord] = (),
        docs: Optional[list] = None,
        use_reranker: bool = False,
        retriever: Any | None = None,
    ):
        if retriever is None:
            # 延迟导入较重的 Chroma/Embedding 依赖，使离线技能抽取与单测无需加载模型。
            from retriever.hybrid_retriever import HybridRetriever

            retriever = HybridRetriever(docs=docs, use_reranker=use_reranker)
        self.retriever = retriever
        self.records: list[JobRecord] = []
        self._record_ids: set[str] = set()
        initial_documents = []
        for record in records:
            if record.evidence_id and record.evidence_id not in self._record_ids:
                self._record_ids.add(record.evidence_id)
                self.records.append(record)
                initial_documents.append(record.to_document())
        # 批量写入避免每条 JD 都重建一次 BM25 索引。
        if initial_documents:
            self.retriever.add_documents(initial_documents)

    def add(self, record: JobRecord) -> bool:
        """写入检索库，同时维护本次建库记录；按 evidence_id 去重。"""
        if not record.evidence_id or record.evidence_id in self._record_ids:
            return False
        self.retriever.add_documents([record.to_document()])
        self._record_ids.add(record.evidence_id)
        self.records.append(record)
        return True

    def retrieve(self, query: str, k: int = 12) -> list[JobRecord]:
        """唯一的召回入口。生成阶段请把返回值传给 ``generate_from_records``。"""
        seen: set[str] = set()
        records: list[JobRecord] = []
        for document in self.retriever.search(query, k=k):
            record = JobRecord.from_document(document.metadata, document.page_content)
            if record.evidence_id and record.evidence_id not in seen:
                seen.add(record.evidence_id)
                records.append(record)
        return records

    @staticmethod
    def extract_skills(record: JobRecord) -> dict[str, _SkillMention]:
        """提取单条 JD 的技能；结果按标题和描述缓存，避免多轮 Prompt 重复计算。"""
        cached = _extract_skills_cached(record.title, record.description)
        return {
            skill: _SkillMention(snippets=list(snippets), required=required)
            for skill, snippets, required in cached
        }

    @staticmethod
    def _canonical_skill_name(skill: str) -> str:
        """将 LLM 的“Python编程”等表述归一到图谱使用的技能节点。"""
        cleaned = _normalise_text(skill)
        chinese_tokens = set(jieba.lcut(cleaned))
        for canonical, aliases in SKILL_PATTERNS.items():
            if cleaned.lower() == canonical.lower() or any(
                alias in chinese_tokens if re.search(r"[\u4e00-\u9fff]", alias) else _contains_term(cleaned, alias)
                for alias in aliases
            ):
                return canonical
        return cleaned

    @classmethod
    def build_skill_evidence(
        cls, records: Sequence[JobRecord], skills: Optional[Sequence[str]] = None
    ) -> list[SkillEvidence]:
        """仅基于 ``records`` 聚合技能证据；不会访问向量库或执行任何检索。"""
        requested = {cls._canonical_skill_name(skill) for skill in skills or () if _normalise_text(skill)}
        aggregates: dict[str, list[tuple[JobRecord, _SkillMention]]] = defaultdict(list)
        seen_records: set[str] = set()
        for record in records:
            # 同一 JD 在 retriever 两路召回时只计算一次。
            if not record.evidence_id or record.evidence_id in seen_records:
                continue
            seen_records.add(record.evidence_id)
            for skill, mention in cls.extract_skills(record).items():
                if not requested or skill in requested:
                    aggregates[skill].append((record, mention))
        for skill in requested:
            aggregates.setdefault(skill, [])

        evidence: list[SkillEvidence] = []
        for skill, matches in aggregates.items():
            providers = {record.provider for record, _ in matches if record.provider}
            companies = {record.company for record, _ in matches if record.company}
            source_types = {record.source_type for record, _ in matches if record.source_type}
            all_snippets = [snippet for _, mention in matches for snippet in mention.snippets]
            snippets = all_snippets[:3]
            count = len(matches)
            required_signals = sum(mention.required for _, mention in matches)
            consistency = _cross_company_consistency(all_snippets)
            # 可信度采用饱和证据强度 + 多源熵近似 + 跨公司表述一致性。
            # 这样同一来源堆叠的 JD 不会线性抬高分数，且两条偶发证据不足以直接通过。
            evidence_strength = 1 - math.exp(-0.55 * count)
            provider_diversity = len(providers) / max(count, 1)
            company_diversity = len(companies) / max(count, 1)
            source_diversity = len(source_types) / max(count, 1)
            confidence = (
                0.40 * evidence_strength
                + 0.20 * provider_diversity
                + 0.15 * company_diversity
                + 0.10 * source_diversity
                + 0.15 * consistency
            )
            confidence = round(min(confidence, 1.0), 2)
            evidence.append(
                SkillEvidence(
                    skill=skill,
                    evidence_ids=[record.evidence_id for record, _ in matches],
                    evidence_count=count,
                    provider_count=len(providers),
                    source_type_count=len(source_types),
                    confidence=confidence,
                    status=(
                        "已验证"
                        if count >= 2 and len(companies) >= 2 and confidence >= 0.65
                        else "待审核"
                    ),
                    snippets=snippets,
                    required_signal_count=required_signals,
                    company_count=len(companies),
                    consistency_score=consistency,
                )
            )
        return sorted(
            evidence,
            key=lambda item: (item.required_signal_count > 0, item.confidence, item.evidence_count, item.skill),
            reverse=True,
        )

    @staticmethod
    def build_llm_verified_skill_evidence(
        candidates: Sequence[dict[str, Any]], verification_payload: Optional[dict[str, Any]], records: Sequence[JobRecord]
    ) -> list[tuple[str, SkillEvidence]]:
        """将验证智能体的语义裁定转换为技能证据。

        此方法只读取验证智能体给出的 evidence_ids 和 JD 元数据；刻意不调用
        ``extract_skills`` / ``_extract_skills_cached``，从而与离线规则机制解耦。
        """
        by_id = {record.evidence_id: record for record in records}
        raw_verifications = verification_payload.get("verifications", []) if isinstance(verification_payload, dict) else []
        verification_index: dict[tuple[str, str], dict[str, Any]] = {}
        for item in raw_verifications if isinstance(raw_verifications, list) else []:
            if not isinstance(item, dict):
                continue
            name = _normalise_text(item.get("name", ""))
            category = _normalise_text(item.get("category", ""))
            if name and category in {"required", "bonus"}:
                verification_index[(name.casefold(), category)] = item

        result: list[tuple[str, SkillEvidence]] = []
        for candidate in candidates:
            name = _normalise_text(candidate.get("name", ""))
            category = candidate.get("category", "")
            if not name or category not in {"required", "bonus"}:
                continue
            verification = verification_index.get((name.casefold(), category), {})
            verdict = str(verification.get("verdict", "insufficient")).lower()
            if verdict not in {"supported", "unsupported", "insufficient"}:
                verdict = "insufficient"
            try:
                semantic_confidence = float(verification.get("semantic_confidence", 0.0))
            except (TypeError, ValueError):
                semantic_confidence = 0.0
            semantic_confidence = max(0.0, min(1.0, semantic_confidence))
            raw_ids = verification.get("evidence_ids", [])
            evidence_ids = [item for item in raw_ids if item in by_id][:3] if isinstance(raw_ids, list) else []
            cited = [by_id[item] for item in evidence_ids]
            providers = {record.provider for record in cited if record.provider}
            companies = {record.company for record in cited if record.company}
            source_types = {record.source_type for record in cited if record.source_type}
            count = len(cited)
            # 元数据可靠性不依赖词重叠；由独立证据规模和来源多样性组成。
            metadata_reliability = (
                0.45 * (1 - math.exp(-0.7 * count))
                + 0.25 * (len(providers) / max(count, 1))
                + 0.20 * (len(companies) / max(count, 1))
                + 0.10 * (len(source_types) / max(count, 1))
            )
            confidence = round(0.70 * semantic_confidence + 0.30 * metadata_reliability, 2)
            if verdict != "supported":
                confidence = min(confidence, 0.49)
            status = (
                "已验证"
                if verdict == "supported" and count >= 2 and len(companies) >= 2 and confidence >= 0.70
                else "待审核"
            )
            reason = _normalise_text(verification.get("reason", ""))[:160]
            result.append(
                (
                    category,
                    SkillEvidence(
                        skill=name,
                        evidence_ids=evidence_ids,
                        evidence_count=count,
                        provider_count=len(providers),
                        source_type_count=len(source_types),
                        confidence=confidence,
                        status=status,
                        snippets=[record.description[:180] for record in cited[:3]],
                        required_signal_count=count if category == "required" else 0,
                        company_count=len(companies),
                        consistency_score=semantic_confidence,
                        verifier_verdict=verdict,
                        verifier_reason=reason,
                    ),
                )
            )
        return result

    def to_jsonl(self, path: str | Path) -> None:
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as handle:
            for record in self.records:
                handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")

    @classmethod
    def from_jsonl(cls, path: str | Path, **kwargs: Any) -> "EvidenceStore":
        with Path(path).open("r", encoding="utf-8") as handle:
            records = (JobRecord(**json.loads(line)) for line in handle if line.strip())
            return cls(records, **kwargs)


class JobDefinitionGenerator:
    """由用户描述召回 JD，并从这批固定 JD 中构建岗位定义。"""

    def __init__(self, store: EvidenceStore):
        self.store = store

    def generate(self, requirement: str, *, role_name: Optional[str] = None, k: int = 12) -> JobDefinition:
        records = self.store.retrieve(requirement, k=k)
        return self.generate_from_records(requirement, records, role_name=role_name)

    def generate_from_records(
        self, requirement: str, records: Sequence[JobRecord], *, role_name: Optional[str] = None
    ) -> JobDefinition:
        """核心入口：不检索，只从调用方给定的 JobRecord 提取技能与证据。"""
        unique_records = _unique_records(records)
        skills = EvidenceStore.build_skill_evidence(unique_records)
        required, bonus = self._partition_skills(skills)
        evidence_ids = [record.evidence_id for record in unique_records]
        all_skills = required + bonus
        return JobDefinition(
            role_name=role_name or self._display_role_name(requirement),
            core_responsibilities=self._responsibilities(unique_records),
            required_skills=required,
            bonus_skills=bonus,
            typical_scenarios=self._scenarios(unique_records),
            evidence_summary={
                "retrieved_jd_count": len(unique_records),
                "total_evidence_count": len(self.store.records),
                "verified_skill_count": sum(item.status == "已验证" for item in all_skills),
                "pending_review_skill_count": sum(item.status == "待审核" for item in all_skills),
                "evidence_ids": evidence_ids,
                "evidence_scope": "仅使用本次 retrieve 返回的 JobRecord；未执行二次技能检索。",
            },
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def _display_role_name(requirement: str) -> str:
        requirement = _normalise_text(requirement)
        return requirement if len(requirement) <= 40 else "待人工命名的新兴岗位"

    @staticmethod
    def _partition_skills(skills: Sequence[SkillEvidence]) -> tuple[list[SkillEvidence], list[SkillEvidence]]:
        # 任职要求上下文命中的优先进入必备技能；若文本未显式分段，补足高可信技能。
        required = [item for item in skills if item.required_signal_count > 0][:8]
        required_names = {item.skill for item in required}
        for item in skills:
            if len(required) >= min(5, len(skills)):
                break
            if item.skill not in required_names:
                required.append(item)
                required_names.add(item.skill)
        bonus = [item for item in skills if item.skill not in required_names][:8]
        return required, bonus

    @staticmethod
    def _responsibilities(records: Sequence[JobRecord]) -> list[dict[str, Any]]:
        return _extract_grounded_sentences(
            records,
            anchors=("负责", "参与", "主导", "搭建", "开发", "设计", "优化", "实施", "交付", "维护", "推动"),
            field="text",
            limit=5,
        )

    @staticmethod
    def _scenarios(records: Sequence[JobRecord]) -> list[dict[str, Any]]:
        return _extract_grounded_sentences(
            records,
            anchors=("应用于", "用于", "场景", "行业", "面向", "智能客服", "知识库问答", "金融", "电商", "安全", "医疗", "制造"),
            field="name",
            limit=4,
        )


def _extract_grounded_sentences(
    records: Sequence[JobRecord], *, anchors: Sequence[str], field: str, limit: int
) -> list[dict[str, Any]]:
    """从 JD 原句抽取职责/场景；无明确原文时返回空列表而非生成套话。"""
    results: list[dict[str, Any]] = []
    fingerprints: list[set[str]] = []
    for record in records:
        for sentence in re.split(r"[\n。；;]", record.description):
            sentence = re.sub(r"^\s*(?:[（(]?[一二三四五六七八九十\d]+[）).、:：-]?|[-•])\s*", "", sentence)
            sentence = _normalise_text(sentence)
            if not (12 <= len(sentence) <= 180) or not any(anchor in sentence for anchor in anchors):
                continue
            tokens = _content_tokens(sentence)
            if any(len(tokens & existing) / max(len(tokens | existing), 1) >= 0.82 for existing in fingerprints):
                continue
            fingerprints.append(tokens)
            results.append(
                {
                    field: sentence,
                    "evidence_ids": [record.evidence_id],
                    "status": "已验证",
                    "extraction_method": "jd_sentence_extract",
                }
            )
            if len(results) >= limit:
                return results
    return results


class LLMJobDefinitionGenerator(JobDefinitionGenerator):
    """通过 JobDefinitionAgent 生成带引用的候选，再在同一证据集内核验。"""

    @staticmethod
    def build_prompt(requirement: str, records: Sequence[JobRecord]) -> str:
        from generator.llm_client import JobDefinitionAgent

        evidence = JobDefinitionAgent.build_evidence_payload(records)
        return f"用户岗位定义需求：{requirement}\n可用 JD 证据（JSON）：\n{json.dumps(evidence, ensure_ascii=False)}"

    def generate_with_llm(
        self,
        requirement: str,
        llm_client: Optional[Any] = None,
        *,
        verifier_client: Optional[Any] = None,
        claim_verifier_client: Optional[Any] = None,
        semantic_fallback: Optional[Any] = None,
        role_name: Optional[str] = None,
        k: int = 12,
    ) -> JobDefinition:
        records = self.store.retrieve(requirement, k=k)
        try:
            from generator.llm_client import JobDefinitionAgent

            payload = JobDefinitionAgent(llm_client).extract(requirement, records)
        except Exception:
            return self.generate_from_records(requirement, records, role_name=role_name)
        if not isinstance(payload, dict):
            return self.generate_from_records(requirement, records, role_name=role_name)

        candidates = _agent_skill_candidates(payload)
        try:
            from generator.llm_client import SkillVerifierAgent

            verification_payload = SkillVerifierAgent(verifier_client or llm_client).verify(candidates, records)
        except Exception:
            # 验证模型不可用时保留候选，但全部待审核；不能回退到规则词表验证。
            verification_payload = None
        verified_skills = EvidenceStore.build_llm_verified_skill_evidence(candidates, verification_payload, records)
        proposed_required = [item for category, item in verified_skills if category == "required"]
        proposed_bonus = [item for category, item in verified_skills if category == "bonus"]
        responsibilities = _validate_agent_claims(
            payload.get("core_responsibilities"),
            records,
            field="text",
            verifier_client=claim_verifier_client or llm_client,
            semantic_fallback=semantic_fallback,
        )
        scenarios = _validate_agent_claims(
            payload.get("typical_scenarios"),
            records,
            field="name",
            verifier_client=claim_verifier_client or llm_client,
            semantic_fallback=semantic_fallback,
        )
        all_skills = proposed_required + proposed_bonus
        summary = {
            "retrieved_jd_count": len(records),
            "total_evidence_count": len(self.store.records),
            "verified_skill_count": sum(item.status == "已验证" for item in all_skills),
            "pending_review_skill_count": sum(item.status == "待审核" for item in all_skills),
            "evidence_ids": [record.evidence_id for record in records],
            "evidence_scope": "仅使用本次 retrieve 返回的 JobRecord；抽取和验证均未调用规则技能匹配。",
        }
        summary["llm_proposed_skill_count"] = len(candidates)
        summary["verifier_available"] = verification_payload is not None
        summary["verified_by_agent_count"] = sum(item.status == "已验证" for _, item in verified_skills)
        summary["pending_skill_review_count"] = sum(item.status == "待审核" for _, item in verified_skills)
        summary["llm_claims_pending_review"] = sum(
            item.get("status") == "待审核" for item in responsibilities + scenarios
        )
        return JobDefinition(
            role_name=_normalise_text(payload.get("role_name", "")) or role_name or self._display_role_name(requirement),
            core_responsibilities=responsibilities,
            required_skills=proposed_required,
            bonus_skills=proposed_bonus,
            typical_scenarios=scenarios,
            evidence_summary=summary,
            generated_at=datetime.now(timezone.utc).isoformat(),
            generation_mode="llm_double_agent_verified",
        )


def _unique_records(records: Sequence[JobRecord]) -> list[JobRecord]:
    unique: list[JobRecord] = []
    seen: set[str] = set()
    for record in records:
        if record.evidence_id and record.evidence_id not in seen:
            seen.add(record.evidence_id)
            unique.append(record)
    return unique


def _agent_skill_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """保留抽取智能体的技能原貌及类别，供验证智能体逐项核验。"""
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for field, category in (("required_skills", "required"), ("bonus_skills", "bonus")):
        value = payload.get(field, [])
        if not isinstance(value, list):
            continue
        for item in value:
            name = _normalise_text(item.get("name", "") if isinstance(item, dict) else item)
            if not name or (name.casefold(), category) in seen:
                continue
            seen.add((name.casefold(), category))
            raw_ids = item.get("evidence_ids", []) if isinstance(item, dict) else []
            candidates.append(
                {
                    "name": name,
                    "category": category,
                    "claimed_evidence_ids": raw_ids if isinstance(raw_ids, list) else [],
                }
            )
    return candidates


def _agent_claim_candidates(value: Any, *, field: str) -> list[dict[str, Any]]:
    """将抽取智能体的职责/场景结果转为验证智能体的固定输入。"""
    if not isinstance(value, list):
        return []
    kind = "responsibility" if field == "text" else "scenario"
    candidates: list[dict[str, Any]] = []
    for item in value[:5]:
        text = _normalise_text(item.get(field, item.get("text", "")) if isinstance(item, dict) else item)
        if not text:
            continue
        raw_ids = item.get("evidence_ids", []) if isinstance(item, dict) else []
        candidates.append(
            {
                "kind": kind,
                "text": text,
                "claimed_evidence_ids": raw_ids if isinstance(raw_ids, list) else [],
            }
        )
    return candidates


def _validate_agent_claims(
    value: Any,
    records: Sequence[JobRecord],
    *,
    field: str,
    verifier_client: Optional[Any] = None,
    semantic_fallback: Optional[Any] = None,
) -> list[dict[str, Any]]:
    """优先用职责/场景验证智能体，调用失败时回退至滑窗向量余弦相似度。"""
    candidates = _agent_claim_candidates(value, field=field)
    if not candidates:
        return []
    try:
        from generator.llm_client import ClaimVerifierAgent

        payload = ClaimVerifierAgent(verifier_client).verify(candidates, records)
        validated = _claims_from_verifier(payload, candidates, records, field=field)
        if validated is not None:
            return validated
    except Exception:
        pass

    from rag.semantic_verifier import SlidingWindowSemanticVerifier

    fallback = semantic_fallback or SlidingWindowSemanticVerifier()
    semantic_results = fallback.verify(candidates, records)
    return [
        {
            field: item["text"],
            "evidence_ids": item.get("evidence_ids", []),
            "status": item.get("status", "待审核"),
            "semantic_confidence": item.get("semantic_confidence", 0.0),
            "jd_match_scores": item.get("jd_match_scores", {}),
            "verification_method": item.get("verification_method", "sliding_window_embedding"),
            "window_tokens": item.get("window_tokens", 400),
            "overlap_tokens": item.get("overlap_tokens", 64),
            "reason": item.get("reason", ""),
            "extraction_method": "llm_agent",
        }
        for item in semantic_results
    ]


def _claims_from_verifier(
    payload: Any, candidates: Sequence[dict[str, Any]], records: Sequence[JobRecord], *, field: str
) -> list[dict[str, Any]] | None:
    """将验证智能体结果映射回候选；无有效结构时返回 None 触发向量回退。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("verifications"), list):
        return None
    by_id = {record.evidence_id: record for record in records}
    kind = "responsibility" if field == "text" else "scenario"
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for item in payload["verifications"]:
        if isinstance(item, dict):
            text = _normalise_text(item.get("text", ""))
            item_kind = _normalise_text(item.get("kind", ""))
            if text and item_kind in {"responsibility", "scenario"}:
                index[(item_kind, text)] = item
    validated: list[dict[str, Any]] = []
    for candidate in candidates:
        verification = index.get((kind, candidate["text"]))
        if verification is None:
            validated.append(
                {
                    field: candidate["text"],
                    "evidence_ids": [],
                    "status": "待审核",
                    "semantic_confidence": 0.0,
                    "verification_method": "claim_verifier_agent",
                    "reason": "验证智能体未返回该候选的独立结论",
                    "extraction_method": "llm_agent",
                }
            )
            continue
        verdict = str(verification.get("verdict", "insufficient")).lower()
        try:
            confidence = max(0.0, min(1.0, float(verification.get("semantic_confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0
        raw_ids = verification.get("evidence_ids", [])
        evidence_ids = [item for item in raw_ids if item in by_id][:3] if isinstance(raw_ids, list) else []
        status = "已验证" if verdict == "supported" and evidence_ids and confidence >= 0.70 else "待审核"
        validated.append(
            {
                field: candidate["text"],
                "evidence_ids": evidence_ids,
                "status": status,
                "semantic_confidence": confidence,
                "verification_method": "claim_verifier_agent",
                "verifier_verdict": verdict,
                "reason": _normalise_text(verification.get("reason", ""))[:160],
                "extraction_method": "llm_agent",
            }
        )
    return validated


def build_evidence_store_from_csv(
    paths: Sequence[str | Path], *, max_rows: int | None = 5000, years: Iterable[str] | None = None, **store_kwargs: Any
) -> EvidenceStore:
    from loader.csv_loader import CSVJobLoader

    loader = CSVJobLoader()
    return EvidenceStore(loader.iter_records(paths, max_rows=max_rows, years=set(years) if years else None), **store_kwargs)


def export_definition(definition: JobDefinition, json_path: str | Path, csv_path: str | Path | None = None) -> None:
    output = Path(json_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(definition.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    if csv_path is None:
        return
    with Path(csv_path).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["role_name", "skill", "category", "status", "confidence", "evidence_count", "provider_count", "company_count", "source_type_count", "consistency_score", "verifier_verdict", "verifier_reason", "required_signal_count", "evidence_ids", "snippets"])
        writer.writeheader()
        for category, items in (("必备技能", definition.required_skills), ("加分技能", definition.bonus_skills)):
            for item in items:
                writer.writerow({
                    "role_name": definition.role_name,
                    "skill": item.skill,
                    "category": category,
                    "status": item.status,
                    "confidence": item.confidence,
                    "evidence_count": item.evidence_count,
                    "provider_count": item.provider_count,
                    "company_count": item.company_count,
                    "source_type_count": item.source_type_count,
                    "consistency_score": item.consistency_score,
                    "verifier_verdict": item.verifier_verdict,
                    "verifier_reason": item.verifier_reason,
                    "required_signal_count": item.required_signal_count,
                    "evidence_ids": ";".join(item.evidence_ids),
                    "snippets": " | ".join(item.snippets),
                })
