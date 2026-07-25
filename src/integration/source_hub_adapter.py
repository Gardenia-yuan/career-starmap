"""Adapt ``jd-source-hub`` candidates to the existing main preprocessing input."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

from .lineage import LineageCrosswalk


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "dict"):
        return value.dict()
    raise TypeError("candidate must be a mapping or Pydantic model")


def _first(source: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = source.get(key)
        if value not in (None, "", []):
            return value
    return None


def _location(candidate: Mapping[str, Any]) -> tuple[str | None, str | None]:
    structured = candidate.get("structured_data") or {}
    if not isinstance(structured, Mapping):
        structured = {}
    city = _first(structured, "city", "工作城市")
    district = _first(structured, "district", "工作区域")
    if city:
        return str(city), str(district) if district else None
    raw = str(candidate.get("location_raw") or "").strip()
    if not raw:
        return None, None
    parts = [part.strip() for part in re.split(r"[·,/|]", raw) if part.strip()]
    return parts[0], parts[1] if len(parts) > 1 else None


def _year(candidate: Mapping[str, Any]) -> int:
    raw = str(candidate.get("publish_time_raw") or "")
    match = re.search(r"20(?:2[0-9])", raw)
    if match:
        return int(match.group())
    fetched = candidate.get("fetched_at")
    if isinstance(fetched, datetime):
        return fetched.year
    match = re.search(r"20(?:2[0-9])", str(fetched or ""))
    return int(match.group()) if match else datetime.now().year


def _description(candidate: Mapping[str, Any]) -> str:
    full_text = str(candidate.get("full_text") or "").strip()
    if full_text:
        return full_text
    sections = candidate.get("sections") or []
    values: list[str] = []
    for section in sections:
        if isinstance(section, Mapping):
            text = str(section.get("text") or "").strip()
        else:
            text = str(getattr(section, "text", "") or "").strip()
        if text:
            values.append(text)
    return "\n".join(values)


@dataclass(frozen=True)
class NormalizationEnvelope:
    source_row: dict[str, Any]
    year: int
    lineage: LineageCrosswalk

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "source_row": dict(self.source_row),
            "year": self.year,
            "lineage": self.lineage.to_dict(),
        }


def candidate_to_normalization_envelope(
    candidate: Any,
    persisted: Any | None = None,
) -> NormalizationEnvelope:
    source = _as_mapping(candidate)
    status = str(source.get("fetch_status") or "success")
    if status == "failed":
        raise ValueError("failed acquisition candidates cannot enter normalization")
    structured = source.get("structured_data") or {}
    if not isinstance(structured, Mapping):
        structured = {}
    city, district = _location(source)
    year = _year(source)
    row = {
        "招聘岗位": source.get("title_raw") or "",
        "企业名称": source.get("company_raw") or "",
        "工作城市": city or "",
        "工作区域": district or "",
        "职位描述": _description(source),
        "最低月薪": _first(structured, "min_salary", "最低月薪") or "",
        "最高月薪": _first(structured, "max_salary", "最高月薪") or "",
        "学历要求": _first(structured, "education", "学历要求") or "",
        "要求经验": _first(structured, "experience", "要求经验") or "",
        "招聘人数": _first(structured, "recruit_num", "招聘人数") or "",
        "招聘类别": _first(structured, "industry", "招聘类别") or "",
        "人工智能关键词": _first(structured, "ai_keyword", "人工智能关键词") or "",
        "来源": source.get("source_name") or "",
        "来源URL": str(source.get("source_url") or ""),
        "采集时间": str(source.get("fetched_at") or ""),
    }
    return NormalizationEnvelope(
        source_row=row,
        year=year,
        lineage=LineageCrosswalk.from_source_hub(source, persisted),
    )
