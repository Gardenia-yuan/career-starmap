"""Build canonical boundary objects from native module records."""

from __future__ import annotations

from typing import Any, Mapping

from .lineage import LineageCrosswalk


def _canonical_entities(
    values: Any,
    *,
    id_field: str,
) -> list[dict[str, Any]]:
    """Preserve normalized entities without inferring missing semantics."""

    entities: list[dict[str, Any]] = []
    for value in values or []:
        if isinstance(value, str):
            value = {"standard_name": value}
        if not isinstance(value, Mapping):
            continue
        name = str(value.get("standard_name") or value.get("name") or "").strip()
        if not name:
            continue
        try:
            confidence = max(
                0.0,
                min(1.0, float(value.get("confidence", 0.0) or 0.0)),
            )
        except (TypeError, ValueError):
            confidence = 0.0
        entities.append(
            {
                "id": str(value.get(id_field) or value.get("id") or ""),
                "standard_name": name,
                "confidence": confidence,
                "evidence": str(value.get("evidence") or ""),
                "source_type": value.get("source_type"),
                "category": value.get("category"),
                "is_pending": bool(value.get("is_pending")),
            }
        )
    return entities


def canonical_normalized_jd(record: Mapping[str, Any]) -> dict[str, Any]:
    """Translate a native main-pipeline row into ``NormalizedJD v1``.

    The main pipeline keeps its historical ``jd_id`` and
    ``normalized_skills`` fields.  This function is the explicit boundary
    translation; it does not mutate or reinterpret the extraction result.
    """

    lineage = LineageCrosswalk.from_normalized(record)
    try:
        year = int(record.get("year"))
    except (TypeError, ValueError) as exc:
        raise ValueError("normalized JD requires an integer year") from exc
    raw_title = str(record.get("raw_job_title") or "").strip()
    standard_name = str(record.get("standard_job_name") or raw_title).strip()
    description = str(
        record.get("cleaned_description") or record.get("jd_text") or ""
    ).strip()
    if not raw_title or not standard_name or not description:
        raise ValueError("normalized JD requires title, standard job name and description")

    raw_skills = record.get("skills") or record.get("normalized_skills") or []
    skills: list[dict[str, Any]] = []
    for item in raw_skills:
        if isinstance(item, str):
            item = {"standard_name": item, "confidence": 1.0}
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("standard_name") or item.get("name") or "").strip()
        if not name:
            continue
        skills.append(
            {
                "skill_id": str(item.get("skill_id") or ""),
                "standard_name": name,
                "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.0) or 0.0))),
                "evidence": str(item.get("evidence") or ""),
                "source_type": item.get("source_type"),
                "skill_level": item.get("skill_level"),
                "category": item.get("category"),
                "layer": item.get("parent_skill") or item.get("layer"),
                "is_pending": bool(item.get("is_pending")),
            }
        )
    if not skills:
        for name in record.get("unique_skill_names") or []:
            if str(name).strip():
                skills.append(
                    {
                        "skill_id": "",
                        "standard_name": str(name).strip(),
                        "confidence": 0.0,
                        "evidence": "",
                        "source_type": None,
                        "skill_level": None,
                        "category": None,
                        "layer": None,
                        "is_pending": False,
                    }
                )

    responsibilities = _canonical_entities(
        record.get("normalized_responsibilities"),
        id_field="responsibility_id",
    )
    scenarios = _canonical_entities(
        record.get("normalized_scenarios"),
        id_field="scenario_id",
    )
    source_name = (
        record.get("source_name")
        or record.get("source_platform")
        or record.get("source_file")
    )
    published_at = record.get("published_at") or record.get("publish_time")

    return {
        "schema_version": "1.0",
        "normalized_jd_id": lineage.normalized_jd_id,
        "year": year,
        "raw_job_title": raw_title,
        "standard_job_name": standard_name,
        "cleaned_description": description,
        "skills": skills,
        "responsibilities": responsibilities,
        "scenarios": scenarios,
        "dictionary_version": record.get("dictionary_version") or "production",
        "pipeline_run_id": record.get("pipeline_run_id"),
        "company": record.get("company"),
        "city": record.get("city"),
        "district": record.get("district"),
        "published_at": published_at,
        "source_platform": record.get("source_platform"),
        "source_file": record.get("source_file"),
        "source_row": record.get("source_row"),
        "source": {
            "name": source_name,
            "type": record.get("source_type"),
            "url": record.get("source_url"),
            "published_at": published_at,
            "fetched_at": record.get("fetched_at"),
            "raw_job_id": record.get("raw_job_id") or record.get("source_job_id"),
        },
        "standard_job_id": record.get("standard_job_id"),
        "job_family": record.get("job_family"),
        "salary_min": record.get("salary_min"),
        "salary_max": record.get("salary_max"),
        "normalized_education": record.get("normalized_education"),
        "normalized_experience": record.get("normalized_experience"),
        "recruitment_count": record.get("recruitment_count"),
        "extraction_confidence": record.get("extraction_confidence"),
        "lineage": lineage.to_dict(),
    }
