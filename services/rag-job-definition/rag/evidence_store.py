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
    snippet_matches_source,
)
from .io import write_chain_log  # 引入全局函数


class EvidenceStore:
    def __init__(
        self, 
        records: Iterable[JobRecord] = (), 
        docs: Optional[list] = None, 
        use_reranker: bool = False, 
        retriever: Any | None = None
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

    def retrieve_with_scores(
        self,
        query: str,
        k: int = 12,
        candidate_k: Optional[int] = None,
    ) -> list[tuple[JobRecord, float]]:
        """唯一的召回入口。生成阶段请把返回值传给 ``generate_from_records``。"""

        result_k = max(1, k)
        retrieval_depth = max(result_k, candidate_k or result_k)
        search_with_scores = getattr(self.retriever, "search_with_scores", None)
        if callable(search_with_scores):
            try:
                matches = search_with_scores(
                    query,
                    k=result_k,
                    candidate_k=retrieval_depth,
                )
            except TypeError:
                # Keep injected and legacy retrievers that only accept query/k.
                matches = search_with_scores(query, k=result_k)
        else:
            # Backward compatibility for the original retriever contract and
            # lightweight injected test/offline retrievers.
            matches = (
                (document, 1.0 / rank)
                for rank, document in enumerate(
                    self.retriever.search(query, k=result_k), start=1
                )
            )

        seen, records = set(), []
        for document, score in matches:
            record = JobRecord.from_document(document.metadata, document.page_content)
            if record.evidence_id and record.evidence_id not in seen:
                seen.add(record.evidence_id)
                records.append((record, score))
        return records

    extract_skills = staticmethod(extract_skills)
    _canonical_skill_name = staticmethod(canonical_skill_name)

    def retrieve(self, query: str, k: int = 12) -> list[JobRecord]:
        """仅返回 JobRecord 列表，忽略相关性分数。"""
        return [record for record, _ in self.retrieve_with_scores(query, k=k)]

    def retrieve_vector_with_scores(
        self, query: str, k: int = 12
    ) -> list[tuple[JobRecord, float]]:
        """Use the vector leg directly for reproducible vector-only baselines."""
        vector_retriever = getattr(self.retriever, "vector_retriever", None)
        search = getattr(vector_retriever, "get_relevant_documents", None)
        if not callable(search):
            return self.retrieve_with_scores(query, k=k)

        seen: set[str] = set()
        records: list[tuple[JobRecord, float]] = []
        for document, score in search(query, k=max(1, k)):
            record = JobRecord.from_document(document.metadata, document.page_content)
            if record.evidence_id and record.evidence_id not in seen:
                seen.add(record.evidence_id)
                records.append((record, score))
        return records

    @classmethod
    def build_skill_evidence(
        cls, 
        records: Sequence[JobRecord], 
        skills: Optional[Sequence[str]] = None
    ) -> list[SkillEvidence]:
        """从 JD 证据库中聚合技能证据，按技能去重、统计、评分。"""

        requested = {canonical_skill_name(skill) for skill in skills or () if normalise_text(skill)}
        aggregates: dict[str, list[tuple[JobRecord, SkillMention]]] = defaultdict(list)
        seen_records: set[str] = set()
        for record in records:
            # 同一 JD 在 retriever 两路召回时只计算一次。
            if not record.evidence_id or record.evidence_id in seen_records:
                continue
            seen_records.add(record.evidence_id)
            for skill, mention in extract_skills(record).items():
                normalized_skill = canonical_skill_name(skill)  # 关键：确保归一化一致
                if not requested or normalized_skill in requested:
                    aggregates[normalized_skill].append((record, mention))
        for skill in requested:
            aggregates.setdefault(skill, [])

        evidence = []
        for skill, matches in aggregates.items():
            providers = {record.provider for record, _ in matches if record.provider}
            companies = {record.company for record, _ in matches if record.company}
            source_types = {record.source_type for record, _ in matches if record.source_type}
            all_snippets = [snippet for _, mention in matches for snippet in mention.snippets]
            all_companies = [company for _, mention in matches for company in mention.companies]
            snippets = all_snippets[:3]
            count = len(matches)
            required_signals = sum(mention.required for _, mention in matches)
            consistency = cross_company_consistency(all_snippets, all_companies)
            # 可信度采用饱和证据强度 + 多源熵近似 + 跨公司表述一致性。
            # 这样同一来源堆叠的 JD 不会线性抬高分数，且两条偶发证据不足以直接通过。
            evidence_strength = 1 - math.exp(-0.55 * count)
            company_diversity = len(companies) / max(count, 1)
            source_diversity = len(source_types) / max(count, 1)
            confidence = (
                0.40 * evidence_strength    #0.40 0.20 0.15 0.10 0.15
                # + 0.20 * provider_diversity
                + 0.30 * company_diversity
                + 0.25 * source_diversity
                + 0.05 * consistency    # 0.15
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

        evidence = sorted(
            evidence, 
            key=lambda item: (item.confidence, item.evidence_count, item.skill),  # item.required_signal_count > 0, # 
            reverse=True
        )

        write_chain_log(
            agent_name="evidence_store", 
            input_data={
                "records": [record.to_dict() for record in records],
                "skills": list(skills) if skills else None,
            },
            model_raw=[skill_evidence.to_dict() for skill_evidence in evidence]
        )

        return evidence

    @staticmethod
    def build_llm_verified_skill_evidence(
        candidates: Sequence[dict[str, Any]], 
        verification_payload: Optional[dict[str, Any]], 
        records: Sequence[JobRecord]
    ) -> list[tuple[str, SkillEvidence]]:
        """将验证智能体的语义裁定转换为技能证据。

        此方法只读取验证智能体给出的 evidence_ids 和 JD 元数据；刻意不调用
        ``extract_skills`` / ``_extract_skills_cached``，从而与离线规则机制解耦。
        """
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
            # 元数据可靠性不依赖词重叠；由独立证据规模和来源多样性组成。
            evidence_strength = 1 - math.exp(-0.7 * count)
            company_diversity = len(companies) / max(count, 1)
            source_diversity = len(source_types) / max(count, 1)
            metadata_reliability = (
                0.45 * evidence_strength
                # + 0.25 * provider_diversity
                + 0.20 * company_diversity
                + 0.10 * source_diversity
            )
            confidence = round(0.70 * semantic_confidence + 0.30 * metadata_reliability, 2)
            if verdict != "supported":
                confidence = min(confidence, 0.49)
            snippet_complete = len(snippets) >= min(2, len(evidence_ids)) if evidence_ids else False
            status = "已验证" if verdict == "supported" and count >= 2 and len(companies) >= 2 and confidence >= 0.70 and snippet_complete else "待审核"
            reason = normalise_text(verification.get("reason", ""))[:160]
            if evidence_ids and not snippet_complete:
                reason = f"{reason}；验证智能体未返回可核验的逐条证据片段".strip("；")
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
                        snippets=snippets, 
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
            def parse_record(line: str) -> JobRecord:
                data = json.loads(line)
                # "text" was persisted by an older build, but it is a
                # computed JobRecord property rather than a constructor field.
                data.pop("text", None)
                return JobRecord(**data)

            records = (parse_record(line) for line in handle if line.strip())
            return cls(records, **kwargs)


def _validated_agent_snippets(
    value: Any,
    evidence_ids:
    Sequence[str],
    by_id: dict[str, JobRecord]
) -> list[str]:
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
        source = by_id[evidence_id].description
        if snippet and snippet_matches_source(snippet, source):
            snippets.append(snippet)
    return snippets
