"""Synchronous orchestration for the seven-layer competition workflow."""

from __future__ import annotations

import hashlib
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from src.analytics.job_ability_evolution import EvolutionConfig, calculate_evolution
from src.discovery.new_job_discovery import (
    DiscoveryConfig,
    build_vocab,
    build_year_graph,
    discover_emerging_seed_clusters,
    discover_year_clusters,
    evaluate_cluster,
    idf_weights,
    record_year,
)
from src.integration.knowledge_graph_adapter import (
    ability_changes_to_graph_payload,
    merge_graph_payloads,
    normalized_jd_to_graph_payload,
)
from src.integration.candidate_pipeline_adapter import CandidatePipelineAdapter
from src.integration.rag_adapter import rag_definition_to_graph_payload
from src.integration.rag_runtime import build_evidence_constrained_definition
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.integration.trust import assess_evidence_group
from src.platform.catalog import DEMO_RESUME
from src.platform.service import PlatformService


def _digest(*parts: Any) -> str:
    value = "|".join(str(part) for part in parts)
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _demo_candidate(
    index: int,
    *,
    year: int,
    title: str,
    description: str,
    company: str,
) -> dict[str, Any]:
    source_name = "competition_demo_open_a" if index % 2 else "competition_demo_open_b"
    source_job_id = f"demo-{year}-{index:03d}"
    return {
        "schema_version": "1.0",
        "source_name": source_name,
        "source_job_id": source_job_id,
        "source_url": f"https://demo.local/jobs/{source_job_id}",
        "fetched_at": f"{year}-07-01T00:00:00Z",
        "publish_time_raw": f"{year}-06-15",
        "fetch_status": "success",
        "title_raw": title,
        "company_raw": company,
        "location_raw": "北京·海淀",
        "full_text": description,
        "identity_hash": _digest(company, title),
        "content_hash": _digest(description, index % 2),
        "structured_data": {
            "education": "本科",
            "experience": "3-5年",
            "industry": "人工智能",
        },
    }


def competition_demo_candidates() -> list[dict[str, Any]]:
    """Return a deterministic two-window demo with no external network calls."""

    records: list[dict[str, Any]] = []
    for index in range(10):
        records.append(
            _demo_candidate(
                index,
                year=2025,
                title="Java开发工程师",
                company=f"基线科技{index + 1}",
                description=(
                    "负责人工智能平台后端开发与服务维护。岗位要求：熟练掌握 Java、"
                    "Spring MVC、MySQL、Redis 与 Git，具备微服务开发经验。"
                ),
            )
        )
    for index in range(10):
        records.append(
            _demo_candidate(
                20 + index,
                year=2026,
                title="Java开发工程师",
                company=f"演化科技{index + 1}",
                description=(
                    "负责大模型智能体平台后端开发与可靠交付。岗位要求：熟练掌握 Java、"
                    "Spring Cloud、Kafka、Kubernetes 与 Redis，具备云原生微服务经验。"
                ),
            )
        )
    for index in range(10):
        records.append(
            _demo_candidate(
                40 + index,
                year=2026,
                title="AI智能体编排工程师",
                company=f"智能科技{index + 1}",
                description=(
                    "负责企业 AI 智能体工作流设计与交付，应用于企业知识库问答场景。"
                    "任职要求：熟练掌握 Python、大语言模型、RAG、LangChain、"
                    "LangGraph、MCP、向量数据库和 FastAPI，具备智能体开发与模型评估经验。"
                ),
            )
        )
    return records


def _trust_record(candidate: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "title": candidate.get("title_raw"),
        "company": candidate.get("company_raw"),
        "provider": candidate.get("source_name"),
        "published_at": candidate.get("publish_time_raw"),
        "description": candidate.get("full_text"),
        "content_hash": candidate.get("content_hash"),
    }


def _discover_new_jobs(
    records: Sequence[dict[str, Any]],
) -> tuple[
    list[dict[str, Any]],
    dict[str, list[str]],
    dict[str, list[dict[str, Any]]],
]:
    years = sorted({record_year(record) for record in records if record_year(record)})
    if not years:
        return [], {}, {}
    selected_year = years[-1]
    target_records = [record for record in records if record_year(record) == selected_year]
    prior_records = [record for record in records if (record_year(record) or 9999) < selected_year]
    config = DiscoveryConfig(
        emerging_seed_min_support=max(3, min(20, len(target_records) // 4 or 3))
    )
    skill_names, duty_names, scenario_names = build_vocab(records)
    global_idf = idf_weights(records)
    graph = build_year_graph(target_records, global_idf, skill_names, config)
    clusters = discover_year_clusters(selected_year, target_records, graph, config)
    clusters.extend(
        discover_emerging_seed_clusters(
            selected_year,
            target_records,
            prior_records,
            graph,
            clusters,
            skill_names,
            config,
        )
    )
    lookup = {str(record.get("jd_id")): record for record in records}
    candidates: list[dict[str, Any]] = []
    support: dict[str, list[str]] = {}
    evidence_by_candidate: dict[str, list[dict[str, Any]]] = {}
    for index, cluster in enumerate(clusters, start=1):
        candidate, evidence = evaluate_cluster(
            cluster,
            records,
            lookup,
            global_idf,
            skill_names,
            duty_names,
            scenario_names,
            selected_year,
            target_records,
            config,
            index,
        )
        candidates.append(candidate)
        support[candidate["candidate_id"]] = list(cluster.get("support_jd_ids") or [])
        evidence_by_candidate[candidate["candidate_id"]] = [dict(item) for item in evidence]
    candidates.sort(
        key=lambda item: (
            -int(item.get("candidate_gate_passed", False)),
            int((item.get("window_support") or {}).get("support_job_count") or 0),
            -float(item.get("novelty_score") or 0),
            -float(item.get("overall_score") or 0),
        )
    )
    return candidates, support, evidence_by_candidate


def _select_new_job_support(
    candidates: Sequence[Mapping[str, Any]],
    support: Mapping[str, list[str]],
    records: Sequence[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not candidates:
        raise ValueError("new-job discovery produced no ability cluster")
    selected = dict(candidates[0])
    selected_ids = set(support.get(str(selected.get("candidate_id"))) or [])
    supporting_records = [
        record for record in records if str(record.get("jd_id")) in selected_ids
    ]
    if not supporting_records:
        supporting_records = [
            record
            for record in records
            if record.get("job_is_pending") and record_year(record) == selected.get("target_window")
        ]
    if not supporting_records:
        supporting_records = list(records[-12:])
    return selected, supporting_records[:50]


def _new_job_name(candidate: Mapping[str, Any]) -> str:
    aliases = [str(value).strip() for value in candidate.get("aliases") or [] if str(value).strip()]
    return aliases[0] if aliases else str(candidate.get("tentative_name") or "待审核新岗位")


class ClosedLoopService:
    """Connect existing layer implementations without replacing their methods."""

    def __init__(self, *, dictionary_version: str = "production") -> None:
        self.dictionary_version = dictionary_version
        self.cleaner = SourceHubCleaningBridge(dictionary_version)
        self.platform = PlatformService(dictionary_version=dictionary_version)
        self.candidate_pipeline = CandidatePipelineAdapter()

    def run(
        self,
        *,
        candidates: Sequence[Mapping[str, Any]] | None = None,
        resume_text: str | None = None,
    ) -> dict[str, Any]:
        started_at = datetime.now(UTC)
        source_records = [dict(record) for record in (candidates or competition_demo_candidates())]
        if not source_records:
            raise ValueError("closed-loop run requires at least one source record")

        cleaning = self.cleaner.normalize_batch(source_records)
        normalized = cleaning["records"]
        if not normalized:
            raise ValueError("all source records were rejected during cleaning")
        trust = assess_evidence_group([_trust_record(record) for record in source_records]).to_dict()

        new_job_candidates, support, evidence_by_candidate = _discover_new_jobs(normalized)
        new_job_candidates = [
            self.candidate_pipeline.govern(
                candidate,
                evidence_by_candidate.get(str(candidate.get("candidate_id")), []),
            )
            for candidate in new_job_candidates
        ]
        selected_candidate, definition_records = _select_new_job_support(
            new_job_candidates,
            support,
            normalized,
        )
        role_name = _new_job_name(selected_candidate)
        definition = build_evidence_constrained_definition(
            definition_records,
            requirement=(
                f"{role_name}："
                + "、".join(selected_candidate.get("required_skills") or [])
            ),
            role_name=role_name,
        )
        definition.setdefault("minimum_education", "本科")
        definition.setdefault("minimum_experience_years", 3)
        definition["discovery"] = {
            "candidate_id": selected_candidate.get("candidate_id"),
            "classification": selected_candidate.get("classification"),
            "classification_reason": selected_candidate.get("classification_reason"),
            "overall_score": selected_candidate.get("overall_score"),
            "review_status": selected_candidate.get("review_status"),
        }
        definition["candidate_governance"] = {
            "candidate_id": selected_candidate.get("candidate_id"),
            "evidence_ids": list(selected_candidate.get("evidence_ids") or []),
            "review_status": selected_candidate.get("review_status"),
            "publication_review_status": selected_candidate.get(
                "publication_review_status"
            ),
            "published": selected_candidate.get("published"),
            "governance": dict(selected_candidate.get("governance") or {}),
        }

        target_year = max(record_year(record) or 0 for record in normalized)
        evolution = calculate_evolution(
            normalized,
            EvolutionConfig(),
            target_year=target_year,
        )
        changes = self.candidate_pipeline.ability_updates(evolution["changes"])
        evolution["changes"] = changes

        graph_payload = merge_graph_payloads(
            [
                rag_definition_to_graph_payload(definition),
                ability_changes_to_graph_payload(changes),
                merge_graph_payloads(
                    normalized_jd_to_graph_payload(record) for record in normalized
                ),
            ]
        )

        profile = self.platform.parse_resume_text(resume_text or DEMO_RESUME)
        diagnosis = self.platform.diagnose(
            resume_profile=profile,
            target_role=definition,
        )
        elapsed_ms = round((datetime.now(UTC) - started_at).total_seconds() * 1000, 2)
        skill_count = len(
            {
                item.get("standard_name")
                for record in normalized
                for item in record.get("normalized_skills") or []
                if item.get("standard_name")
            }
        )
        change_counts = dict(Counter(item["change_type"] for item in changes))
        return {
            "schema_version": "1.0",
            "run_id": f"run_{uuid.uuid4().hex}",
            "status": "completed",
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(UTC).isoformat(),
            "elapsed_ms": elapsed_ms,
            "data_scope": "bundled_demo" if candidates is None else "user_supplied",
            "layers": [
                {
                    "index": 1,
                    "name": "多源数据层",
                    "status": "completed",
                    "metrics": {
                        "input_count": len(source_records),
                        "source_count": len({item.get("source_name") for item in source_records}),
                    },
                },
                {
                    "index": 2,
                    "name": "数据清洗与可信度评估层",
                    "status": "completed",
                    "metrics": {
                        "accepted_count": cleaning["accepted_count"],
                        "rejected_count": cleaning["rejected_count"],
                        "trust_score": trust.get("overall_score"),
                    },
                },
                {
                    "index": 3,
                    "name": "岗位与能力抽取层",
                    "status": "completed",
                    "metrics": {"normalized_jd_count": len(normalized), "skill_count": skill_count},
                },
                {
                    "index": 4,
                    "name": "新岗位发现与既有岗位能力更新层",
                    "status": "review_required",
                    "metrics": {
                        "candidate_count": len(new_job_candidates),
                        "ability_change_count": len(changes),
                        "change_types": change_counts,
                    },
                },
                {
                    "index": 5,
                    "name": "岗位能力知识图谱层",
                    "status": "preview_ready",
                    "metrics": {
                        "node_count": len(graph_payload["nodes"]),
                        "relationship_count": len(graph_payload["relationships"]),
                    },
                },
                {
                    "index": 6,
                    "name": "简历解析与人岗匹配层",
                    "status": "completed",
                    "metrics": {
                        "resume_skill_count": len(profile.get("skills") or []),
                        "match_score": diagnosis["match"]["score"],
                    },
                },
                {
                    "index": 7,
                    "name": "可视化展示与学习路径推荐层",
                    "status": "completed",
                    "metrics": {
                        "learning_step_count": len(
                            diagnosis["learning_path"].get("steps") or []
                        )
                    },
                },
            ],
            "source": {
                "records": source_records,
                "trust": trust,
            },
            "cleaning": cleaning,
            "extraction": {"records": normalized},
            "discovery": {
                "selected_candidate": selected_candidate,
                "candidates": new_job_candidates,
                "job_definition": definition,
            },
            "evolution": evolution,
            "graph": graph_payload,
            "resume": {"profile": profile, **diagnosis},
            "review_payloads": {
                "job_definition": definition,
                "ability_change": {"changes": changes},
            },
        }
