import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from app.domain.jd_record import JD_EN_TO_ZH, JD_FIELDS_EN, JD_ZH_TO_EN, JDBusinessFields

DEFAULT_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "人工智能": (
        "人工智能",
        "artificial intelligence",
        "machine learning",
        "deep learning",
        "large language model",
        "大模型",
    ),
    "大数据": ("大数据", "big data", "data engineering", "spark", "hadoop", "flink"),
    "智能系统": (
        "智能系统",
        "intelligent system",
        "intelligent",
        "robotics",
        "autonomous system",
        "机器人",
    ),
    "物联网": ("物联网", "internet of things", "iot"),
}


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


def classify_configured_themes(
    *values: str | None,
    keyword_groups: Mapping[str, Sequence[str]] | None = None,
) -> tuple[list[str], str | None]:
    return match_primary_categories(
        " ".join(value for value in values if value),
        keyword_groups or DEFAULT_THEME_KEYWORDS,
    )


def parse_salary_range(
    value: str | None,
) -> tuple[float | None, float | None, str | None, str | None]:
    """Parse an explicit numeric salary range without inferring missing units."""

    text = compact_text(value)
    if not text:
        return None, None, None, None
    match = re.search(
        r"(?P<low>\d+(?:\.\d+)?)\s*[-~—–至]\s*(?P<high>\d+(?:\.\d+)?)\s*(?P<unit>[kK万千]?)",
        text,
    )
    if not match:
        return None, None, None, None
    multiplier = {"k": 1000.0, "万": 10000.0, "千": 1000.0, "": 1.0}[match.group("unit").lower()]
    interval = "year" if any(token in text for token in ("/年", "每年", "年薪")) else "month"
    low, high = normalize_monthly_salary(
        float(match.group("low")) * multiplier,
        float(match.group("high")) * multiplier,
        interval,
    )
    return low, high, "CNY", interval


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
