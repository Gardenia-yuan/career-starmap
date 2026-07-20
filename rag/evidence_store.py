"""JD 证据库、离线词表聚合与 LLM 验证结果落库。"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from .models import JobRecord, SkillEvidence
from .skill_extraction import (
    SkillMention,
    canonical_skill_name,
    cross_company_consistency,
    extract_skills,
    normalise_text,
)


class EvidenceStore:
    def __init__(self, records: Iterable[JobRecord] = (), docs: Optional[list] = None, use_reranker: bool = False, retriever: Any | None = None):
        if retriever is None:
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
        if initial_documents:
            self.retriever.add_documents(initial_documents)

    def add(self, record: JobRecord) -> bool:
        if not record.evidence_id or record.evidence_id in self._record_ids:
            return False
        self.retriever.add_documents([record.to_document()])
        self._record_ids.add(record.evidence_id)
        self.records.append(record)
        return True

    def retrieve(self, query: str, k: int = 12) -> list[JobRecord]:
        seen, records = set(), []
        for document in self.retriever.search(query, k=k):
            record = JobRecord.from_document(document.metadata, document.page_content)
            if record.evidence_id and record.evidence_id not in seen:
                seen.add(record.evidence_id)
                records.append(record)
        return records

    extract_skills = staticmethod(extract_skills)
    _canonical_skill_name = staticmethod(canonical_skill_name)

    @classmethod
    def build_skill_evidence(cls, records: Sequence[JobRecord], skills: Optional[Sequence[str]] = None) -> list[SkillEvidence]:
        requested = {canonical_skill_name(skill) for skill in skills or () if normalise_text(skill)}
        aggregates: dict[str, list[tuple[JobRecord, SkillMention]]] = defaultdict(list)
        seen_records: set[str] = set()
        for record in records:
            if not record.evidence_id or record.evidence_id in seen_records:
                continue
            seen_records.add(record.evidence_id)
            for skill, mention in extract_skills(record).items():
                if not requested or skill in requested:
                    aggregates[skill].append((record, mention))
        for skill in requested:
            aggregates.setdefault(skill, [])

        evidence = []
        for skill, matches in aggregates.items():
            providers = {record.provider for record, _ in matches if record.provider}
            companies = {record.company for record, _ in matches if record.company}
            source_types = {record.source_type for record, _ in matches if record.source_type}
            all_snippets = [snippet for _, mention in matches for snippet in mention.snippets]
            count = len(matches)
            consistency = cross_company_consistency(all_snippets)
            confidence = (
                0.40 * (1 - math.exp(-0.55 * count))
                + 0.20 * (len(providers) / max(count, 1))
                + 0.15 * (len(companies) / max(count, 1))
                + 0.10 * (len(source_types) / max(count, 1))
                + 0.15 * consistency
            )
            confidence = round(min(confidence, 1.0), 2)
            evidence.append(SkillEvidence(
                skill=skill,
                evidence_ids=[record.evidence_id for record, _ in matches],
                evidence_count=count,
                provider_count=len(providers),
                source_type_count=len(source_types),
                confidence=confidence,
                status="已验证" if count >= 2 and len(companies) >= 2 and confidence >= 0.65 else "待审核",
                snippets=all_snippets[:3],
                required_signal_count=sum(mention.required for _, mention in matches),
                company_count=len(companies),
                consistency_score=consistency,
            ))
        return sorted(evidence, key=lambda item: (item.required_signal_count > 0, item.confidence, item.evidence_count, item.skill), reverse=True)

    @staticmethod
    def build_llm_verified_skill_evidence(candidates: Sequence[dict[str, Any]], verification_payload: Optional[dict[str, Any]], records: Sequence[JobRecord]) -> list[tuple[str, SkillEvidence]]:
        """仅使用验证智能体的语义裁定和引用，不调用规则技能抽取。"""
        by_id = {record.evidence_id: record for record in records}
        raw = verification_payload.get("verifications", []) if isinstance(verification_payload, dict) else []
        index = {
            (normalise_text(item.get("name", "")).casefold(), normalise_text(item.get("category", ""))): item
            for item in raw if isinstance(item, dict) and normalise_text(item.get("name", ""))
        } if isinstance(raw, list) else {}
        result = []
        for candidate in candidates:
            name, category = normalise_text(candidate.get("name", "")), candidate.get("category", "")
            if not name or category not in {"required", "bonus"}:
                continue
            verification = index.get((name.casefold(), category), {})
            verdict = str(verification.get("verdict", "insufficient")).lower()
            verdict = verdict if verdict in {"supported", "unsupported", "insufficient"} else "insufficient"
            try:
                semantic_confidence = max(0.0, min(1.0, float(verification.get("semantic_confidence", 0.0))))
            except (TypeError, ValueError):
                semantic_confidence = 0.0
            raw_ids = verification.get("evidence_ids", [])
            evidence_ids = [item for item in raw_ids if item in by_id][:3] if isinstance(raw_ids, list) else []
            cited = [by_id[item] for item in evidence_ids]
            snippets = _validated_agent_snippets(verification.get("evidence_snippets"), evidence_ids, by_id)
            providers = {record.provider for record in cited if record.provider}
            companies = {record.company for record in cited if record.company}
            source_types = {record.source_type for record in cited if record.source_type}
            count = len(cited)
            metadata_reliability = (
                0.45 * (1 - math.exp(-0.7 * count))
                + 0.25 * (len(providers) / max(count, 1))
                + 0.20 * (len(companies) / max(count, 1))
                + 0.10 * (len(source_types) / max(count, 1))
            )
            confidence = round(0.70 * semantic_confidence + 0.30 * metadata_reliability, 2)
            if verdict != "supported":
                confidence = min(confidence, 0.49)
            snippet_complete = len(snippets) == len(evidence_ids) and bool(evidence_ids)
            status = "已验证" if verdict == "supported" and count >= 2 and len(companies) >= 2 and confidence >= 0.70 and snippet_complete else "待审核"
            reason = normalise_text(verification.get("reason", ""))[:160]
            if evidence_ids and not snippet_complete:
                reason = f"{reason}；验证智能体未返回可核验的逐条证据片段".strip("；")
            result.append((category, SkillEvidence(
                skill=name, 
                evidence_ids=evidence_ids, 
                evidence_count=count,
                provider_count=len(providers), 
                source_type_count=len(source_types), 
                confidence=confidence,
                status=status, 
                snippets=snippets, 
                required_signal_count=count if category == "required" else 0,
                company_count=len(companies), 
                consistency_score=semantic_confidence,
                verifier_verdict=verdict, 
                verifier_reason=reason,
            )))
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
            return cls((JobRecord(**json.loads(line)) for line in handle if line.strip()), **kwargs)


def _validated_agent_snippets(value: Any, evidence_ids: Sequence[str], by_id: dict[str, JobRecord]) -> list[str]:
    """仅保存验证智能体返回且可在对应 JD 原文中定位的 evidence snippet。"""
    if not isinstance(value, list):
        return []
    raw_map = {
        item.get("evidence_id"): normalise_text(item.get("snippet", ""))
        for item in value if isinstance(item, dict) and item.get("evidence_id")
    }
    snippets = []
    for evidence_id in evidence_ids:
        snippet = raw_map.get(evidence_id, "")
        source = normalise_text(by_id[evidence_id].description)
        if snippet and normalise_text(snippet) in source:
            snippets.append(snippet)
    return snippets
