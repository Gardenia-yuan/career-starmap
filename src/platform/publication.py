"""Build a safe graph publication preview from an approved review item."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from src.integration.knowledge_graph_adapter import ability_changes_to_graph_payload
from src.integration.rag_adapter import rag_definition_to_graph_payload
from src.platform.request_models import AbilityChangeInput, JobDefinitionInput


def build_publication_preview(review_item: Mapping[str, Any]) -> dict[str, Any]:
    """Convert approved content without writing to an external graph database.

    Item-level approval never upgrades a pending nested RAG claim.  Those claims
    stay on ``CANDIDATE_*`` relationships and therefore remain ineligible for
    formal publication until their own evidence status is verified.
    """

    if review_item.get("status") != "approved":
        raise ValueError("only approved review items can generate publication preview")
    item_type = str(review_item.get("item_type") or "")
    raw_payload = review_item.get("payload")
    if not isinstance(raw_payload, Mapping):
        raise TypeError("review payload must be an object")

    blockers: list[str] = []
    input_change_count: int | None = None
    try:
        if item_type == "job_definition":
            payload = JobDefinitionInput.model_validate(raw_payload).to_payload()
            graph = rag_definition_to_graph_payload(payload)
        elif item_type == "ability_change":
            raw_changes = raw_payload.get("changes")
            if raw_changes is None:
                raw_changes = [raw_payload]
            if not isinstance(raw_changes, list) or not raw_changes:
                raise ValueError(
                    "ability_change payload requires a non-empty changes list"
                )
            changes: list[dict[str, Any]] = []
            for index, value in enumerate(raw_changes, start=1):
                change = AbilityChangeInput.model_validate(value).to_payload()
                evidence_ids = change.get("representative_jd_ids") or []
                if not evidence_ids:
                    blockers.append(f"第 {index} 条能力变化缺少 representative_jd_ids")
                if change.get("change_type") == "删除候选" and change.get(
                    "partial_year"
                ):
                    blockers.append(f"第 {index} 条删除候选来自不完整年度")
                # This explicit, approved publication context is the auditable
                # decision that advances the separate publication gate. Normal
                # closed-loop and adapter outputs remain pending/unpublished.
                changes.append({
                    **change,
                    "review_status": "approved",
                    "publication_review_status": "approved",
                    "published": True,
                })
            input_change_count = len(changes)
            graph = ability_changes_to_graph_payload(changes)
        else:
            raise ValueError(f"unsupported review item_type: {item_type}")
    except ValidationError as exc:
        raise ValueError(f"approved review payload is invalid: {exc}") from exc

    relationships = graph.get("relationships") or []
    candidate_count = sum(
        str(relation.get("type") or "").startswith("CANDIDATE_")
        for relation in relationships
        if isinstance(relation, Mapping)
    )
    formal_count = len(relationships) - candidate_count
    if item_type == "job_definition":
        for relation in relationships:
            if not isinstance(relation, Mapping):
                blockers.append("图谱关系结构无效")
                continue
            relation_type = str(relation.get("type") or "")
            if relation_type.startswith("CANDIDATE_"):
                continue
            evidence_ids = (relation.get("properties") or {}).get("evidence_ids")
            if evidence_ids is None:
                evidence_id = (relation.get("properties") or {}).get("evidence_id")
                evidence_ids = [evidence_id] if evidence_id else []
            if not evidence_ids:
                blockers.append(
                    f"正式关系 {relation_type or 'UNKNOWN'} 缺少 evidence_id"
                )
    if input_change_count is not None and len(relationships) != input_change_count:
        blockers.append(
            "能力变化输入数量与图谱关系数量不一致，可能存在重复或被适配器忽略的记录"
        )
    if not relationships:
        blockers.append("没有可发布的图谱关系")

    blockers = list(dict.fromkeys(blockers))
    return {
        "schema_version": "1.0",
        "publication_status": "preview_only",
        "writes_performed": False,
        "review": {
            "item_id": review_item.get("item_id"),
            "item_type": item_type,
            "version": review_item.get("version"),
            "reviewer_note": review_item.get("reviewer_note"),
        },
        "graph_payload": graph,
        "formal_relationship_count": formal_count,
        "candidate_relationship_count": candidate_count,
        "external_publish_eligible": candidate_count == 0 and not blockers,
        "publication_blockers": blockers,
        "notice": (
            "此接口只生成可审计预览，不连接或写入 Neo4j；"
            "CANDIDATE_* 关系必须补充证据并单独核验。"
        ),
    }
