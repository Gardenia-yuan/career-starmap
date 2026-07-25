"""岗位定义生成：离线规则路径与 LLM 双智能体路径。"""

from __future__ import annotations

import re
import json
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from .evidence_store import EvidenceStore
from .models import JobDefinition, JobRecord, SkillEvidence
from .skill_extraction import content_tokens, normalise_text, snippet_matches_source
from .io import write_chain_log  # 引入全局函数


class JobDefinitionGenerator:
    """由用户描述召回 JD，并从这批固定 JD 中构建岗位定义。"""

    def __init__(self, store: EvidenceStore):
        self.store = store

    def generate(
        self, 
        requirement: str, 
        *, 
        role_name: Optional[str] = None, 
        k: int = 12
    ) -> JobDefinition:
        records = self.store.retrieve(requirement, k=k)
        return self.generate_from_records(requirement, records, role_name=role_name)

    def generate_from_records(
        self,
        requirement: str,
        records: Sequence[JobRecord],
        *,
        role_name: Optional[str] = None
    ) -> JobDefinition:
        """核心入口：不检索，只从调用方给定的 JobRecord 提取技能与证据。"""

        records = unique_records(records)
        skills = EvidenceStore.build_skill_evidence(records)
        required, bonus = self._partition_skills(skills)
        all_skills = required + bonus
        job_defination = JobDefinition(
            role_name=role_name or self._display_role_name(requirement),
            core_responsibilities=extract_grounded_sentences(records, ("负责", "参与", "主导", "搭建", "开发", "设计", "优化", "实施", "交付", "维护", "推动"), "text", 5),
            required_skills=required,
            bonus_skills=bonus,
            typical_scenarios=extract_grounded_sentences(records, ("应用于", "用于", "场景", "行业", "面向", "智能客服", "知识库问答", "金融", "电商", "安全", "医疗", "制造"), "name", 4),
            evidence_summary={
                "retrieved_jd_count": len(records), "total_evidence_count": len(self.store.records),
                "verified_skill_count": sum(item.status == "已验证" for item in all_skills),
                "pending_review_skill_count": sum(item.status == "待审核" for item in all_skills),
                "evidence_ids": [record.evidence_id for record in records],
                "evidence_scope": "仅使用本次 retrieve 返回的 JobRecord；未执行二次技能检索。",
            },
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        write_chain_log(
            agent_name="llm_job_definition_generator",
            input_data={},
            model_raw=json.dumps(job_defination.to_dict(), ensure_ascii=False, indent=2)
        )
        return job_defination

    @staticmethod
    def _display_role_name(requirement: str) -> str:
        requirement = normalise_text(requirement)
        return requirement if len(requirement) <= 40 else "待人工命名的新兴岗位"

    @staticmethod
    def _partition_skills(skills: Sequence[SkillEvidence]) -> tuple[list[SkillEvidence], list[SkillEvidence]]:
        # 任职要求上下文命中的优先进入必备技能；若文本未显式分段，补足高可信技能。

        required = [item for item in skills if item.required_signal_count > 0][:8]
        names = {item.skill for item in required}
        for item in skills:
            if len(required) >= min(5, len(skills)):
                break
            if item.skill not in names:
                required.append(item)
                names.add(item.skill)
        bonus = [item for item in skills if item.skill not in names][:8]
        return required, bonus


class LLMJobDefinitionGenerator(JobDefinitionGenerator):
    def generate_with_llm(
        self,
        requirement: str,
        llm_client: Optional[Any] = None,
        *,
        verifier_client: Optional[Any] = None,
        claim_verifier_client: Optional[Any] = None,
        semantic_fallback: Optional[Any] = None,
        role_name: Optional[str] = None, k: int = 12
    ) -> JobDefinition:

        records = self.store.retrieve(requirement, k=k)
        try:
            from generator.llm_client import JobDefinitionAgent

            payload = JobDefinitionAgent(llm_client).extract(requirement, records)
        except Exception:
            print("⚠️ 警告：岗位定义智能体不可用，回退至原文规则抽取。")
            return self.generate_from_records(requirement, records, role_name=role_name)
        if not isinstance(payload, dict):
            print("⚠️ 警告：岗位定义智能体返回非字典结构，回退至原文规则抽取。")
            return self.generate_from_records(requirement, records, role_name=role_name)

        candidates = agent_skill_candidates(payload)
        try:
            from generator.llm_client import SkillVerifierAgent

            skill_payload = SkillVerifierAgent(verifier_client or llm_client).verify(candidates, records)
        except Exception:
            print("⚠️ 警告：技能验证智能体不可用，回退至离线词表验证。")
            # 模型验证不可用时，显式回退到离线词表验证。
            skill_payload = None
        if not isinstance(skill_payload, dict) or not isinstance(skill_payload.get("verifications"), list):
            skill_payload = None

        if skill_payload is None:
            required = EvidenceStore.build_skill_evidence(records, [item["name"] for item in candidates if item["category"] == "required"])
            bonus = EvidenceStore.build_skill_evidence(records, [item["name"] for item in candidates if item["category"] == "bonus"])
            verification_mode = "rule_taxonomy_fallback"
        else:
            verified = EvidenceStore.build_llm_verified_skill_evidence(candidates, skill_payload, records)
            required = [item for category, item in verified if category == "required"]
            bonus = [item for category, item in verified if category == "bonus"]
            verification_mode = "llm_verifier_agent"

        responsibilities = validate_agent_claims(
            payload.get("core_responsibilities"), 
            records, 
            field="text", 
            verifier_client=claim_verifier_client or llm_client, 
            semantic_fallback=semantic_fallback
        )

        scenarios = validate_agent_claims(
            payload.get("typical_scenarios"), 
            records, 
            field="name", 
            verifier_client=claim_verifier_client or llm_client, 
            semantic_fallback=semantic_fallback
        )

        all_skills = required + bonus
        job_defination = JobDefinition(
            role_name=normalise_text(payload.get("role_name", "")) or role_name or self._display_role_name(requirement),
            core_responsibilities=responsibilities, 
            required_skills=required, 
            bonus_skills=bonus, 
            typical_scenarios=scenarios,
            evidence_summary={
                "retrieved_jd_count": len(records),
                "total_evidence_count": len(self.store.records),
                "verified_skill_count": sum(item.status == "已验证" for item in all_skills),
                "pending_review_skill_count": sum(item.status == "待审核" for item in all_skills),
                "evidence_ids": [record.evidence_id for record in records],
                "evidence_scope": "仅使用本次 retrieve 返回的 JobRecord；抽取和验证均未调用规则技能匹配。" if verification_mode == "llm_verifier_agent" else "验证模型不可用，技能已回退至规则词表验证。",
                "skill_verification_mode": verification_mode,
                "llm_proposed_skill_count": len(candidates),
                "llm_claims_pending_review": sum(item.get("status") == "待审核" for item in responsibilities + scenarios),
            },
            generated_at=datetime.now(timezone.utc).isoformat(),
            generation_mode="llm_double_agent_verified" if verification_mode == "llm_verifier_agent" else "llm_rule_skill_fallback",
        )

        print(f"✅已基于 {job_defination.evidence_summary['retrieved_jd_count']} 条检索 JD 生成岗位定义，技能验证模式：{verification_mode}。")
        write_chain_log(
            agent_name="llm_job_definition_generator",
            input_data={},
            model_raw=json.dumps(job_defination.to_dict(), ensure_ascii=False, indent=2)
        )
        return job_defination


def unique_records(records: Sequence[JobRecord]) -> list[JobRecord]:
    seen, result = set(), []
    for record in records:
        if record.evidence_id and record.evidence_id not in seen:
            seen.add(record.evidence_id)
            result.append(record)
    return result


def extract_grounded_sentences(records: Sequence[JobRecord], anchors: Sequence[str], field: str, limit: int) -> list[dict[str, Any]]:
    results, fingerprints = [], []
    for record in records:
        for sentence in re.split(r"[\n。；;]", record.description):
            sentence = normalise_text(re.sub(r"^\s*(?:[（(]?[一二三四五六七八九十\d]+[）).、:：-]?|[-•])\s*", "", sentence))
            if not (12 <= len(sentence) <= 180) or not any(anchor in sentence for anchor in anchors):
                continue
            tokens = content_tokens(sentence)
            if any(len(tokens & existing) / max(len(tokens | existing), 1) >= 0.82 for existing in fingerprints):
                continue
            fingerprints.append(tokens)
            results.append(
                {
                    field: sentence, 
                    "evidence_ids": [record.evidence_id], 
                    "status": "已验证", 
                    "extraction_method": "jd_sentence_extract"
                }
            )
            if len(results) >= limit:
                return results
    return results


def agent_skill_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """保留抽取智能体的技能原貌及类别，供验证智能体逐项核验。"""

    candidates, seen = [], set()
    for field, category in (("required_skills", "required"), ("bonus_skills", "bonus")):
        for item in payload.get(field, []) if isinstance(payload.get(field, []), list) else []:
            name = normalise_text(item.get("name", "") if isinstance(item, dict) else item)
            if name and (name.casefold(), category) not in seen:
                seen.add((name.casefold(), category))
                candidates.append(
                    {
                        "name": name,
                        "category": category,
                        "claimed_evidence_ids": item.get("evidence_ids", []) if isinstance(item, dict) else []
                    }
                )
    return candidates


def agent_claim_candidates(value: Any, field: str) -> list[dict[str, Any]]:
    """将抽取智能体的职责/场景结果转为验证智能体的固定输入。"""

    kind = "responsibility" if field == "text" else "scenario"
    result = []
    for item in value[:5] if isinstance(value, list) else []:
        text = normalise_text(item.get(field, item.get("text", "")) if isinstance(item, dict) else item)
        if text:
            result.append(
                {
                    "kind": kind,
                    "text": text,
                    "claimed_evidence_ids": item.get("evidence_ids", []) if isinstance(item, dict) else []
                }
            )
    return result


def validate_agent_claims(
    value: Any,
    records: Sequence[JobRecord],
    *,
    field: str,
    verifier_client: Optional[Any] = None,
    semantic_fallback: Optional[Any] = None
) -> list[dict[str, Any]]:
    """优先用职责/场景验证智能体，调用失败时回退至滑窗向量余弦相似度。"""

    candidates = agent_claim_candidates(value, field)
    if not candidates:
        return []
    try:
        from generator.llm_client import ClaimVerifierAgent

        result = claims_from_verifier(
            ClaimVerifierAgent(verifier_client).verify(candidates, records), 
            candidates, 
            records, 
            field
        )
        if result is not None:
            return result
    except Exception:
        print("⚠️ 警告：职责场景验证智能体不可用，回退至滑窗向量余弦相似度。")
        pass

    from .semantic_verifier import SlidingWindowSemanticVerifier

    fallback = semantic_fallback or SlidingWindowSemanticVerifier()
    semantic_results = fallback.verify(candidates, records)
    return [
        {
            field: item["text"],
            "evidence_ids": item.get("evidence_ids", []),
            "evidence_snippets": item.get("evidence_snippets", []),
            "status": item.get("status", "待审核"),
            "semantic_confidence": item.get("semantic_confidence", 0.0),
            "jd_match_scores": item.get("jd_match_scores", {}),
            "verification_method": item.get("verification_method",
            "sliding_window_embedding"),
            "window_tokens": item.get("window_tokens", 400),
            "overlap_tokens": item.get("overlap_tokens", 64),
            "reason": item.get("reason", ""),
            "extraction_method": "llm_agent"
        }
        for item in semantic_results
    ]


def claims_from_verifier(
    payload: Any,
    candidates: Sequence[dict[str, Any]],
    records: Sequence[JobRecord], field: str
) -> list[dict[str, Any]] | None:
    """将验证智能体结果映射回候选；无有效结构时返回 None 触发向量回退。"""

    if not isinstance(payload, dict) or not isinstance(payload.get("verifications"), list):
        return None
    by_id = {record.evidence_id: record for record in records}
    kind = "responsibility" if field == "text" else "scenario"
    index = {
        (
            normalise_text(item.get("kind", "")), 
            normalise_text(item.get("text", ""))
        ): item for item in payload["verifications"] if isinstance(item, dict)
    }
    result = []
    for candidate in candidates:
        verification = index.get((kind, candidate["text"]))
        if verification is None:
            result.append(
                {
                    field: candidate["text"],
                    "evidence_ids": [],
                    "evidence_snippets": [],
                    "status": "待审核",
                    "semantic_confidence": 0.0,
                    "verification_method": "claim_verifier_agent",
                    "reason": "验证智能体未返回该候选的独立结论",
                    "extraction_method": "llm_agent"
                    }
                )
            continue
        raw_ids = verification.get("evidence_ids", [])
        ids = [item for item in raw_ids if item in by_id][:3] if isinstance(raw_ids, list) else []
        snippets = _claim_snippets(verification.get("evidence_snippets"), ids, by_id)
        try:
            confidence = max(0.0, min(1.0, float(verification.get("semantic_confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0
        verdict = str(verification.get("verdict", "insufficient")).lower()
        status = "已验证" if verdict == "supported" and ids and len(snippets) >= min(2, len(ids)) and confidence >= 0.70 else "待审核"
        result.append(
            {
                field: candidate["text"],
                "evidence_ids": ids,
                "evidence_snippets": snippets,
                "status": status,
                "semantic_confidence": confidence,
                "verification_method": "claim_verifier_agent",
                "verifier_verdict": verdict,
                "reason": normalise_text(verification.get("reason", ""))[:160],
                "extraction_method": "llm_agent"
                }
            )
    return result


def _claim_snippets(
    value: Any, 
    ids: Sequence[str], 
    by_id: dict[str, JobRecord]
) -> list[str]:
    if not isinstance(value, list):
        return []
    mapping = {item.get("evidence_id"): normalise_text(item.get("snippet", "")) for item in value if isinstance(item, dict)}
    return [mapping[item] for item in ids if mapping.get(item) and snippet_matches_source(mapping[item], by_id[item].description)]
