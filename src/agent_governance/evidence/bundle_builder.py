"""Build governance bundles by joining existing candidate and evidence outputs."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence

from pydantic import BaseModel

from ..schemas import EvidenceRecord, EvidenceType, GovernanceBundle, TaskType, TimeWindow
from .source_independence import calculate_source_support


def canonical_hash(value: Any) -> str:
    def encode(item: Any) -> Any:
        if isinstance(item, BaseModel):
            return item.model_dump(mode="json")
        if isinstance(item, Enum):
            return item.value
        raise TypeError(f"无法序列化哈希输入：{type(item).__name__}")

    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=encode
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _text(value: Any) -> str:
    return str(value or "").strip()


def _company_id(row: Mapping[str, Any]) -> str | None:
    explicit = _text(row.get("company_id"))
    if explicit:
        return explicit
    company = unicodedata.normalize(
        "NFKC", _text(row.get("company") or row.get("company_name"))
    ).casefold()
    company = re.sub(r"\s+", "", company)
    if not company:
        return None
    return "COMP_" + hashlib.sha256(company.encode("utf-8")).hexdigest()[:16].upper()


def _source_names(evidence: Mapping[str, Any], record: Mapping[str, Any]) -> list[str]:
    result = {_text(value) for value in evidence.get("source_names") or [] if _text(value)}
    if _text(record.get("source_name")):
        result.add(_text(record.get("source_name")))
    for source in record.get("source_provenance") or []:
        if isinstance(source, Mapping) and _text(source.get("source_name")):
            result.add(_text(source.get("source_name")))
    return sorted(result)


def _source_locators(evidence: Mapping[str, Any], record: Mapping[str, Any]) -> list[str]:
    result = {_text(value) for value in evidence.get("source_urls") or [] if _text(value)}
    for key in ("source_url", "source_version_id"):
        if _text(record.get(key)):
            result.add(_text(record.get(key)))
    for source in record.get("source_provenance") or []:
        if not isinstance(source, Mapping):
            continue
        for key in ("source_url", "version_id", "raw_payload_uri"):
            if _text(source.get(key)):
                result.add(_text(source.get(key)))
    return sorted(result)


def _quality_flags(record: Mapping[str, Any], risk_flags: Iterable[str]) -> list[str]:
    result = {str(value) for value in risk_flags if str(value)}
    quality = record.get("collection_quality") or {}
    if isinstance(quality, Mapping):
        result.update(str(value) for value in quality.get("fetch_warnings") or [] if str(value))
        if quality.get("cross_source_validated"):
            result.add("cross_source_validated")
        if _text(quality.get("fetch_status")) == "partial":
            result.add("partial_fetch")
    return sorted(result)


def _evidence_type(value: Any) -> EvidenceType:
    normalized = _text(value).casefold()
    mapping = {
        "技能": EvidenceType.SKILL,
        "skill": EvidenceType.SKILL,
        "职责": EvidenceType.RESPONSIBILITY,
        "responsibility": EvidenceType.RESPONSIBILITY,
        "场景": EvidenceType.SCENARIO,
        "scenario": EvidenceType.SCENARIO,
        "raw_jd_title": EvidenceType.RAW_JD_TITLE,
        "raw_jd_text": EvidenceType.RAW_JD_TEXT,
    }
    try:
        return mapping[normalized]
    except KeyError as exc:
        raise ValueError(f"未知evidence_type：{value}") from exc


def _risk_by_jd(risk_signals: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for signal in risk_signals:
        signal_type = _text(signal.get("signal_type"))
        for jd_id in signal.get("jd_ids") or []:
            if _text(jd_id) and signal_type:
                result[_text(jd_id)].add(signal_type)
    return result


def _evidence_records(
    subject_kind: str,
    subject_id: str,
    evidence_rows: Iterable[Mapping[str, Any]],
    structured_by_id: Mapping[str, Mapping[str, Any]],
    risk_by_jd: Mapping[str, set[str]],
) -> list[EvidenceRecord]:
    output: list[EvidenceRecord] = []
    for row in evidence_rows:
        jd_id = _text(row.get("jd_id"))
        record = structured_by_id.get(jd_id, {})
        content_hash = _text(row.get("content_hash") or record.get("content_hash")) or None
        if content_hash:
            cluster_id = "CONTENT_" + content_hash.lower()
        else:
            material = _text(record.get("jd_text") or row.get("evidence_text") or jd_id)
            cluster_id = "TEXT_" + hashlib.sha256(material.encode("utf-8")).hexdigest()
        confidence_value = row.get("extraction_confidence")
        try:
            confidence = float(confidence_value) if confidence_value not in (None, "") else None
        except (TypeError, ValueError):
            confidence = None
        year_value = row.get("year") if row.get("year") not in (None, "") else record.get("year")
        try:
            year = int(year_value) if year_value not in (None, "") else None
        except (TypeError, ValueError):
            year = None
        kwargs = {
            "candidate_id": subject_id if subject_kind == "candidate" else None,
            "change_id": subject_id if subject_kind == "change" else None,
        }
        output.append(EvidenceRecord(
            evidence_id=_text(row.get("evidence_id")),
            **kwargs,
            jd_id=jd_id,
            source_names=_source_names(row, record),
            source_locators=_source_locators(row, record),
            company_id=_company_id(record),
            published_at=_text(row.get("publish_time") or record.get("publish_time")) or None,
            year=year,
            evidence_type=_evidence_type(row.get("evidence_type") or row.get("item_type")),
            evidence_text=_text(row.get("evidence_text")),
            standard_item=_text(row.get("standard_item") or row.get("item_name")) or None,
            extraction_confidence=confidence,
            duplicate_cluster_id=cluster_id,
            content_hash=content_hash,
            source_quality_flags=_quality_flags(record, risk_by_jd.get(jd_id, set())),
            raw_job_title=_text(row.get("raw_job_title") or record.get("raw_job_title")) or None,
        ))
    return output


def _finalize_bundle(payload: dict[str, Any]) -> GovernanceBundle:
    hash_payload = {**payload, "bundle_hash": ""}
    payload["bundle_hash"] = canonical_hash(hash_payload)
    return GovernanceBundle.model_validate(payload)


def build_new_job_bundles(
    candidates: Sequence[Mapping[str, Any]],
    evidence_rows: Sequence[Mapping[str, Any]],
    structured_records: Sequence[Mapping[str, Any]],
    clusters: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    input_hash: str,
    config_hash: str,
    risk_signals: Sequence[Mapping[str, Any]] = (),
    max_candidates: int = 3,
) -> list[GovernanceBundle]:
    structured_by_id = {_text(row.get("jd_id")): row for row in structured_records if _text(row.get("jd_id"))}
    clusters_by_id = {_text(row.get("cluster_id")): row for row in clusters}
    evidence_by_subject: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_subject[_text(row.get("candidate_id"))].append(row)
    risk_by_jd = _risk_by_jd(risk_signals)
    output: list[GovernanceBundle] = []
    for candidate in candidates[:max_candidates]:
        subject_id = _text(candidate.get("candidate_id"))
        cluster = clusters_by_id.get(_text(candidate.get("source_cluster_id")), {})
        support_ids = list(cluster.get("support_jd_ids") or candidate.get("representative_jd_ids") or [])
        support_records = [structured_by_id[_text(value)] for value in support_ids if _text(value) in structured_by_id]
        records = _evidence_records(
            "candidate", subject_id, evidence_by_subject.get(subject_id, []), structured_by_id, risk_by_jd
        )
        support = calculate_source_support(
            support_records or [structured_by_id[row.jd_id] for row in records if row.jd_id in structured_by_id],
            config["support_thresholds"],
            (flag for jd_id in support_ids for flag in risk_by_jd.get(_text(jd_id), set())),
        )
        target_year = candidate.get("target_window")
        target_year = int(target_year) if target_year not in (None, "") else support.latest_year
        risks = list(dict.fromkeys([
            *support.limitations,
            *(str(value) for value in candidate.get("quality_flags") or [] if str(value)),
            *(("LOW_CONFIDENCE_WINDOW",) if candidate.get("low_confidence_due_to_window_size") else ()),
            *(("BASELINE_FALLBACK_USED",) if candidate.get("baseline_fallback_used") else ()),
            *(("PARTIAL_YEAR_WINDOW",) if candidate.get("target_partial_year") else ()),
            *(("LOW_COMMUNITY_STABILITY",) if candidate.get("community_stability_level") == "LOW" else ()),
            *(("NO_CROSS_ALGORITHM_CONSENSUS",) if candidate.get("cross_algorithm_consensus_count") == 0 else ()),
        ]))
        payload = {
            "bundle_id": f"GOV_NEW_{subject_id}",
            "schema_version": str(config["schema_version"]),
            "workflow_version": str(config["workflow_version"]),
            "task_type": TaskType.NEW_JOB,
            "subject_id": subject_id,
            "source_candidate": dict(candidate),
            "current_rule_classification": _text(candidate.get("classification")),
            "source_support": support,
            "baseline_candidates": list(candidate.get("baseline_candidates") or []),
            "allowed_evidence": records,
            "time_window": TimeWindow(
                start_year=target_year,
                end_year=target_year,
                partial_year=bool(candidate.get("target_partial_year")),
            ),
            "locked_fields": [
                "candidate_gate_passed", "window_support", "sim_final", "decision_source",
                "competition_v3_2_support", "competition_v3_2_stability",
                "competition_v3_2_consensus", "competition_v3_2_role_novelty",
            ],
            "risk_flags": risks,
            "input_hash": input_hash,
            "config_hash": config_hash,
            "bundle_hash": "",
            "formal_publication_allowed": False,
        }
        output.append(_finalize_bundle(payload))
    return output


def _record_has_item(record: Mapping[str, Any], item_type: str, item_id: str) -> bool:
    key = "normalized_skills" if item_type == "技能" else "normalized_responsibilities"
    id_key = "skill_id" if item_type == "技能" else "responsibility_id"
    return any(_text(item.get(id_key)) == item_id for item in record.get(key) or [])


def build_ability_change_bundles(
    changes: Sequence[Mapping[str, Any]],
    evidence_rows: Sequence[Mapping[str, Any]],
    structured_records: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    input_hash: str,
    config_hash: str,
    risk_signals: Sequence[Mapping[str, Any]] = (),
    max_candidates: int = 3,
) -> list[GovernanceBundle]:
    structured_by_id = {_text(row.get("jd_id")): row for row in structured_records if _text(row.get("jd_id"))}
    evidence_by_subject: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_subject[_text(row.get("change_id"))].append(row)
    risk_by_jd = _risk_by_jd(risk_signals)
    output: list[GovernanceBundle] = []
    for change in changes[:max_candidates]:
        subject_id = _text(change.get("change_id"))
        target_year = int(change.get("target_year"))
        baseline_years = [int(value) for value in change.get("baseline_years") or []]
        item_type = _text(change.get("item_type"))
        item_id = _text(change.get("item_id"))
        change_type = _text(change.get("change_type"))
        evidence_years = (
            {target_year}
            if change_type in {"新增候选", "增强", "持续核心"}
            else set(baseline_years)
        )
        support_records = [
            row for row in structured_records
            if _text(row.get("standard_job_id")) == _text(change.get("standard_job_id"))
            and int(row.get("year") or 0) in evidence_years
            and _record_has_item(row, item_type, item_id)
        ]
        records = _evidence_records(
            "change", subject_id, evidence_by_subject.get(subject_id, []), structured_by_id, risk_by_jd
        )
        support = calculate_source_support(
            support_records or [structured_by_id[row.jd_id] for row in records if row.jd_id in structured_by_id],
            config["support_thresholds"],
            (flag for row in support_records for flag in risk_by_jd.get(_text(row.get("jd_id")), set())),
        )
        partial = bool(change.get("partial_year"))
        risks = list(dict.fromkeys([
            *support.limitations,
            *(("PARTIAL_YEAR_OBSERVE_ONLY",) if partial else ()),
            *(("DELETION_REQUIRES_HUMAN_REVIEW",) if change_type == "删除候选" else ()),
            *(("REPLACEMENT_IS_STATISTICAL_ONLY",) if change_type == "替代候选" else ()),
        ]))
        locked = [
            "change_type", "baseline_frequency", "current_frequency", "frequency_difference",
            "partial_year", "competition_change_action",
        ]
        payload = {
            "bundle_id": f"GOV_CHANGE_{subject_id}",
            "schema_version": str(config["schema_version"]),
            "workflow_version": str(config["workflow_version"]),
            "task_type": TaskType.ABILITY_CHANGE,
            "subject_id": subject_id,
            "source_candidate": dict(change),
            "current_rule_classification": change_type,
            "source_support": support,
            "baseline_candidates": [],
            "allowed_evidence": records,
            "time_window": TimeWindow(
                start_year=min([*baseline_years, target_year]),
                end_year=target_year,
                partial_year=partial,
                baseline_years=baseline_years,
            ),
            "locked_fields": locked,
            "risk_flags": risks,
            "input_hash": input_hash,
            "config_hash": config_hash,
            "bundle_hash": "",
            "formal_publication_allowed": False,
        }
        output.append(_finalize_bundle(payload))
    return output
