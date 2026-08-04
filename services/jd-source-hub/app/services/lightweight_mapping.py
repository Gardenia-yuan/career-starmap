import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from app.domain.jd_record import JD_EN_TO_ZH, JD_FIELDS_EN, JD_ZH_TO_EN, JDBusinessFields


def compact_text(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def parse_source_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = compact_text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for pattern in ("%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_monthly_salary(
    minimum: Any,
    maximum: Any,
    interval: str | None,
    *,
    weekly_hours: float | None = None,
    monthly_workdays: float = 21.75,
) -> tuple[float | None, float | None]:
    """Normalize a numeric range to monthly units without currency conversion."""

    low, high = _number(minimum), _number(maximum)
    unit = (interval or "").strip().lower()
    factors = {
        "month": 1.0,
        "monthly": 1.0,
        "year": 1 / 12,
        "yearly": 1 / 12,
        "annual": 1 / 12,
        "week": 52 / 12,
        "weekly": 52 / 12,
        "day": monthly_workdays,
        "daily": monthly_workdays,
    }
    factor: float | None
    if unit in {"hour", "hourly"}:
        if weekly_hours is None:
            return None, None
        factor = weekly_hours * 52 / 12
    else:
        factor = factors.get(unit)
    if factor is None:
        return None, None

    def converted(value: float | None) -> float | None:
        return round(value * factor, 2) if value is not None else None

    return converted(low), converted(high)


def match_primary_categories(
    text: str | None, keyword_groups: Mapping[str, Sequence[str]]
) -> tuple[list[str], str | None]:
    haystack = (text or "").casefold()
    allowed_order = ("人工智能", "大数据", "智能系统", "物联网")
    matches = [
        category
        for category in allowed_order
        if any(keyword.casefold() in haystack for keyword in keyword_groups.get(category, ()))
    ]
    return matches, matches[0] if len(matches) == 1 else None


def build_business_fields(values: Mapping[str, Any] | JDBusinessFields) -> JDBusinessFields:
    if isinstance(values, JDBusinessFields):
        return values
    translated = {JD_ZH_TO_EN.get(key, key): value for key, value in values.items()}
    for field in ("published_date", "closing_date"):
        translated[field] = parse_source_date(translated.get(field))
    published = translated.get("published_date")
    closing = translated.get("closing_date")
    translated["published_year"] = published.year if published else None
    translated["closing_year"] = closing.year if closing else None
    return JDBusinessFields.model_validate(translated)


def serialize_business_fields(
    fields: JDBusinessFields, field_style: Literal["en", "zh"] = "en"
) -> dict[str, Any]:
    values = fields.model_dump(mode="json")
    if field_style == "en":
        return {field: values[field] for field in JD_FIELDS_EN}
    return {JD_EN_TO_ZH[field]: values[field] for field in JD_FIELDS_EN}
