from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JD_FIELD_ALIASES: tuple[tuple[str, str], ...] = (
    ("job_keyword", "岗位关键词"),
    ("company_name", "企业名称"),
    ("job_title", "招聘岗位"),
    ("work_city", "工作城市"),
    ("work_district", "工作区域"),
    ("salary_min_monthly", "最低月薪"),
    ("salary_max_monthly", "最高月薪"),
    ("job_description", "职位描述"),
    ("education_required", "学历要求"),
    ("experience_required", "要求经验"),
    ("headcount", "招聘人数"),
    ("recruitment_type", "招聘类别"),
    ("primary_category", "初级分类"),
    ("company_location", "公司地点"),
    ("work_location", "工作地点"),
    ("published_date", "招聘发布日期"),
    ("closing_date", "招聘结束日期"),
    ("published_year", "招聘发布年份"),
    ("closing_year", "招聘结束年份"),
    ("source", "来源"),
)
JD_FIELDS_EN = [english for english, _ in JD_FIELD_ALIASES]
JD_FIELDS_ZH = [chinese for _, chinese in JD_FIELD_ALIASES]
JD_ZH_TO_EN = {chinese: english for english, chinese in JD_FIELD_ALIASES}
JD_EN_TO_ZH = dict(JD_FIELD_ALIASES)


class JDBusinessFields(BaseModel):
    """Stable acquisition contract. Unknown source values intentionally remain null."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    job_keyword: str | None = None
    company_name: str | None = None
    job_title: str | None = None
    work_city: str | None = None
    work_district: str | None = None
    salary_min_monthly: float | None = None
    salary_max_monthly: float | None = None
    job_description: str | None = None
    education_required: str | None = None
    experience_required: str | None = None
    headcount: int | None = Field(default=None, ge=0)
    recruitment_type: str | None = None
    primary_category: Literal["人工智能", "大数据", "智能系统", "物联网"] | None = None
    company_location: str | None = None
    work_location: str | None = None
    published_date: date | None = None
    closing_date: date | None = None
    published_year: int | None = Field(default=None, ge=1900, le=9999)
    closing_year: int | None = Field(default=None, ge=1900, le=9999)
    source: str | None = None


class JDRecordMeta(BaseModel):
    record_id: str
    raw_job_id: str
    source_job_id: str | None = None
    source_url: str | None = None
    source_name: str
    salary_currency: str | None = None
    salary_interval: str | None = None
    matched_categories: list[str] = Field(default_factory=list)
    raw_payload_uri: str | None = None
    version_number: int
    fetched_at: datetime
    identity_hash: str
    content_hash: str
    missing_fields: list[str] = Field(default_factory=list)
    fetch_warnings: list[str] = Field(default_factory=list)


class JDRecord(BaseModel):
    fields: JDBusinessFields
    meta: JDRecordMeta = Field(alias="_meta")

    model_config = ConfigDict(populate_by_name=True)
