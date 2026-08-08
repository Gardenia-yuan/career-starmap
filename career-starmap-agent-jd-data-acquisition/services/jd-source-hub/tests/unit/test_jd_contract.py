from datetime import date

import pytest

from app.adapters.common import make_candidate
from app.domain.jd_record import JD_FIELDS_EN, JD_FIELDS_ZH, JDBusinessFields
from app.services.lightweight_mapping import (
    build_business_fields,
    match_primary_categories,
    normalize_monthly_salary,
    parse_source_date,
    serialize_business_fields,
)

EXPECTED_EN = [
    "job_keyword",
    "company_name",
    "job_title",
    "work_city",
    "work_district",
    "salary_min_monthly",
    "salary_max_monthly",
    "job_description",
    "education_required",
    "experience_required",
    "headcount",
    "recruitment_type",
    "primary_category",
    "company_location",
    "work_location",
    "published_date",
    "closing_date",
    "published_year",
    "closing_year",
    "source",
]

EXPECTED_ZH = [
    "岗位关键词",
    "企业名称",
    "招聘岗位",
    "工作城市",
    "工作区域",
    "最低月薪",
    "最高月薪",
    "职位描述",
    "学历要求",
    "要求经验",
    "招聘人数",
    "招聘类别",
    "初级分类",
    "公司地点",
    "工作地点",
    "招聘发布日期",
    "招聘结束日期",
    "招聘发布年份",
    "招聘结束年份",
    "来源",
]


def test_business_contract_has_exact_order_and_nulls():
    fields = JDBusinessFields(source="greenhouse")

    assert JD_FIELDS_EN == EXPECTED_EN
    assert JD_FIELDS_ZH == EXPECTED_ZH
    assert list(fields.model_dump()) == EXPECTED_EN
    assert fields.company_name is None
    expected_zh = dict.fromkeys(EXPECTED_ZH)
    expected_zh["来源"] = "greenhouse"
    assert serialize_business_fields(fields, "zh") == expected_zh


@pytest.mark.parametrize(
    ("minimum", "maximum", "interval", "weekly_hours", "expected"),
    [
        (12000, 18000, "month", None, (12000.0, 18000.0)),
        (120000, 240000, "year", None, (10000.0, 20000.0)),
        (3000, 6000, "week", None, (13000.0, 26000.0)),
        (1000, 2000, "day", None, (21750.0, 43500.0)),
        (100, 200, "hour", 40, (17333.33, 34666.67)),
        (100, 200, "hour", None, (None, None)),
    ],
)
def test_salary_conversion_is_mechanical_and_never_converts_currency(
    minimum, maximum, interval, weekly_hours, expected
):
    assert (
        normalize_monthly_salary(
            minimum,
            maximum,
            interval,
            weekly_hours=weekly_hours,
            monthly_workdays=21.75,
        )
        == expected
    )


def test_dates_are_strict_and_years_are_derived():
    assert parse_source_date("2026-08-04") == date(2026, 8, 4)
    assert parse_source_date("2026-08-04T09:30:00+08:00") == date(2026, 8, 4)
    assert parse_source_date("next Friday") is None

    fields = build_business_fields(
        {
            "job_title": "AI Engineer",
            "published_date": "2025/06/01",
            "closing_date": "2026-01-31",
            "source": "ashby",
        }
    )
    assert fields.published_date == date(2025, 6, 1)
    assert fields.closing_date == date(2026, 1, 31)
    assert fields.published_year == 2025
    assert fields.closing_year == 2026


def test_category_matching_is_configured_and_ambiguous_primary_is_null():
    keywords = {
        "人工智能": ["人工智能", "machine learning"],
        "大数据": ["大数据", "spark"],
        "智能系统": ["智能系统", "robotics"],
        "物联网": ["物联网", "iot"],
    }

    assert match_primary_categories("Machine Learning Engineer", keywords) == (
        ["人工智能"],
        "人工智能",
    )
    assert match_primary_categories("Spark and IoT", keywords) == (["大数据", "物联网"], None)
    assert match_primary_categories("普通行政岗位", keywords) == ([], None)


def test_candidate_includes_business_fields_in_content_hash():
    common = dict(
        source_name="greenhouse",
        source_type="api",
        batch_id="batch-1",
        adapter_version="2.0",
        source_job_id="job-1",
        source_url="https://example.test/jobs/1",
        raw_payload_uri="local://raw/1",
        title="Engineer",
        company="ACME",
        location="Shanghai",
        full_text="Build intelligent systems.",
    )
    left = make_candidate(
        **common,
        business_fields={"salary_min_monthly": 10000, "source": "greenhouse"},
        salary_currency="CNY",
        salary_interval="month",
    )
    right = make_candidate(
        **common,
        business_fields={"salary_min_monthly": 20000, "source": "greenhouse"},
        salary_currency="CNY",
        salary_interval="month",
    )

    assert left.schema_version == "2.0"
    assert left.business_fields.company_name == "ACME"
    assert left.business_fields.job_title == "Engineer"
    assert left.business_fields.work_location == "Shanghai"
    assert left.salary_currency == "CNY"
    assert left.content_hash != right.content_hash
