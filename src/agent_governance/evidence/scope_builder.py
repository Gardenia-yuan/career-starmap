"""Build the immutable evidence authorization boundary used by Stage-C tools."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..schemas import DatasetRole, EvidenceScope, EvidenceType, GovernanceBundle, TaskType
from .bundle_builder import canonical_hash


def evidence_scope_hash(scope: EvidenceScope) -> str:
    return canonical_hash(scope.model_dump(mode="json"))


def _text(value: Any) -> str:
    return str(value or "").strip()


def _record_has_item(record: Mapping[str, Any], item_type: str, item_id: str) -> bool:
    key = "normalized_skills" if item_type == "技能" else "normalized_responsibilities"
    id_key = "skill_id" if item_type == "技能" else "responsibility_id"
    return any(_text(item.get(id_key)) == item_id for item in record.get(key) or [])


def build_evidence_scope(
    bundle: GovernanceBundle,
    structured_records: Sequence[Mapping[str, Any]],
    clusters: Sequence[Mapping[str, Any]] = (),
    dataset_role: DatasetRole = DatasetRole.DEVELOPMENT,
    max_records_per_call: int = 5,
    max_total_records: int = 20,
) -> EvidenceScope:
    authorized: list[str] = []
    if bundle.task_type is TaskType.NEW_JOB:
        cluster_id = _text(bundle.source_candidate.get("source_cluster_id"))
        cluster = next(
            (row for row in clusters if _text(row.get("cluster_id")) == cluster_id),
            {},
        )
        authorized = [_text(value) for value in cluster.get("support_jd_ids") or [] if _text(value)]
    else:
        change = bundle.source_candidate
        item_type = _text(change.get("item_type"))
        item_id = _text(change.get("item_id"))
        job_id = _text(change.get("standard_job_id"))
        for row in structured_records:
            try:
                year = int(row.get("year") or 0)
            except (TypeError, ValueError):
                year = 0
            if _text(row.get("standard_job_id")) != job_id:
                continue
            if bundle.time_window.start_year is not None and year < bundle.time_window.start_year:
                continue
            if bundle.time_window.end_year is not None and year > bundle.time_window.end_year:
                continue
            if _record_has_item(row, item_type, item_id):
                authorized.append(_text(row.get("jd_id")))
    if not authorized:
        authorized = [row.jd_id for row in bundle.allowed_evidence]
    authorized = list(dict.fromkeys(value for value in authorized if value))
    structured_by_id = {_text(row.get("jd_id")): row for row in structured_records}
    catalog = [
        {
            "jd_id": jd_id,
            "content_hash": _text(structured_by_id.get(jd_id, {}).get("content_hash")),
            "year": structured_by_id.get(jd_id, {}).get("year"),
            "source_name": _text(structured_by_id.get(jd_id, {}).get("source_name")),
            "record_fingerprint": canonical_hash(structured_by_id.get(jd_id, {})),
        }
        for jd_id in authorized
    ]
    return EvidenceScope(
        scope_id=f"SCOPE_{bundle.subject_id}",
        subject_id=bundle.subject_id,
        task_type=bundle.task_type,
        authorized_jd_ids=authorized,
        allowed_evidence_types=list(EvidenceType),
        time_window=bundle.time_window,
        dataset_role=dataset_role,
        upstream_manifest_hash=bundle.input_hash,
        evidence_catalog_hash=canonical_hash(catalog),
        max_records_per_call=max_records_per_call,
        max_total_records=max_total_records,
        allow_raw_jd_title=True,
        allow_raw_jd_text=True,
    )
