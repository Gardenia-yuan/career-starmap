import io
import json
import zipfile

import pytest
from pydantic import ValidationError

from app.adapters.ashby import AshbyAdapter
from app.adapters.base import DiscoveredTarget, FetchResult
from app.adapters.boss_public import BossPublicPageAdapter
from app.adapters.configurable_html import ConfigurableHTMLAdapter, HTMLAdapterConfig
from app.adapters.file_import import FileImportAdapter
from app.adapters.generic_job_posting import GenericJobPostingAdapter
from app.adapters.greenhouse import GreenhouseAdapter
from app.adapters.lever import LeverAdapter
from app.adapters.registry import AdapterRegistry
from app.domain.errors import (
    AccessDeniedError,
    AdapterParseError,
    AuthenticationRequiredError,
    CaptchaDetectedError,
    PayloadTooLargeError,
)


def result(body, content_type="text/html"):
    return FetchResult(
        target="https://example.test/jobs/1",
        status_code=200,
        content_type=content_type,
        body=body if isinstance(body, bytes) else body.encode(),
    )


@pytest.mark.asyncio
async def test_greenhouse_discover_transform():
    adapter = GreenhouseAdapter("green", "https://api.test/jobs", "ACME")
    targets = await adapter.discover({"jobs": [{"id": 1, "absolute_url": "https://jobs.test/1"}]})
    raw = await adapter.transform(
        targets[0],
        result(
            json.dumps(
                {
                    "id": 1,
                    "title": "Engineer",
                    "absolute_url": "https://jobs.test/1",
                    "location": {"name": "Remote"},
                    "content": "<p>Build things</p>",
                    "created_at": "2026-08-01T10:00:00Z",
                    "metadata": [
                        {"name": "Education", "value": "本科"},
                        {"name": "Experience", "value": "3 years"},
                        {"name": "Employment Type", "value": "Full-time"},
                    ],
                }
            ),
            "application/json",
        ),
        "b",
        "local://x",
    )
    assert raw.title_raw == "Engineer" and raw.company_raw == "ACME"
    assert raw.business_fields.education_required == "本科"
    assert raw.business_fields.experience_required == "3 years"
    assert raw.business_fields.recruitment_type == "Full-time"
    assert raw.business_fields.published_year == 2026
    assert adapter.build_fetch_request(targets[0]).url.endswith("/1")


@pytest.mark.asyncio
async def test_greenhouse_accepts_null_metadata_from_public_api():
    adapter = GreenhouseAdapter("green", "https://api.test/jobs", "ACME")
    target = DiscoveredTarget(target="https://jobs.test/1", source_job_id="1")

    raw = await adapter.transform(
        target,
        result(
            json.dumps(
                {
                    "id": 1,
                    "title": "AI Engineer",
                    "absolute_url": "https://jobs.test/1",
                    "location": {"name": "San Jose, CA"},
                    "content": "<p>Build intelligent systems</p>",
                    "metadata": None,
                }
            ),
            "application/json",
        ),
        "batch",
        "local://greenhouse/1",
    )

    assert raw.title_raw == "AI Engineer"
    assert raw.business_fields.education_required is None


@pytest.mark.asyncio
async def test_lever_has_independent_mapping():
    adapter = LeverAdapter("lever", "https://api.test/postings", "Team")
    targets = await adapter.discover([{"id": "x", "hostedUrl": "https://jobs.test/x"}])
    raw = await adapter.transform(
        targets[0],
        result(
            json.dumps(
                {
                    "id": "x",
                    "text": "Developer",
                    "hostedUrl": "https://jobs.test/x",
                    "descriptionPlain": "Write software",
                    "categories": {"location": "Beijing", "commitment": "Full-time"},
                    "createdAt": 1785542400000,
                    "workplaceType": "hybrid",
                    "salaryRange": {
                        "min": 240000,
                        "max": 360000,
                        "currency": "CNY",
                        "interval": "year",
                    },
                }
            ),
            "application/json",
        ),
        "b",
        "local://x",
    )
    assert raw.location_raw == "Beijing" and raw.title_raw == "Developer"
    assert raw.business_fields.recruitment_type == "Full-time"
    assert raw.business_fields.salary_min_monthly == 20000
    assert raw.business_fields.salary_max_monthly == 30000
    assert raw.salary_currency == "CNY"


@pytest.mark.asyncio
async def test_ashby_public_board_discovery_and_mapping():
    adapter = AshbyAdapter(
        "ashby_demo",
        "https://api.ashbyhq.com/posting-api/job-board/example",
        "Example Co",
    )
    board = {
        "jobs": [
            {
                "id": "ashby-1",
                "title": "Machine Learning Engineer",
                "location": "Shanghai",
                "employmentType": "FullTime",
                "descriptionPlain": "Build AI systems",
                "publishedAt": "2026-08-01T08:00:00Z",
                "jobUrl": "https://jobs.ashbyhq.com/example/ashby-1",
                "compensation": {
                    "summaryComponents": [
                        {
                            "compensationType": "Salary",
                            "minValue": 240000,
                            "maxValue": 360000,
                            "currencyCode": "CNY",
                            "interval": "YEAR",
                        }
                    ]
                },
            }
        ]
    }
    targets = await adapter.discover(board)
    request = adapter.build_fetch_request(targets[0])
    raw = await adapter.transform(
        targets[0],
        result(json.dumps(board), "application/json"),
        "batch",
        "local://ashby",
    )

    assert request.url.endswith("/example?includeCompensation=true")
    assert raw.source_job_id == "ashby-1"
    assert raw.business_fields.company_name == "Example Co"
    assert raw.business_fields.salary_min_monthly == 20000
    assert raw.business_fields.salary_max_monthly == 30000
    assert raw.business_fields.primary_category == "人工智能"
    assert raw.salary_currency == "CNY"


def html_config():
    return HTMLAdapterConfig.model_validate(
        {
            "source_name": "html_demo",
            "list_page": {"url": "https://example.test/jobs", "job_link_selectors": [".jobs a"]},
            "pagination": {"next_page_selectors": ["a.next"], "max_pages": 2},
            "detail_page": {
                "title": [".missing", "h1"],
                "company": [".company"],
                "location": [".location"],
                "description": ["main"],
            },
            "remove": ["nav", ".ad"],
        }
    )


@pytest.mark.asyncio
async def test_configurable_html_discovery_fallback_cleanup_and_pagination():
    adapter = ConfigurableHTMLAdapter(html_config())
    listing = (
        '<div class="jobs"><a href="/jobs/1">one</a></div><a class="next" href="?p=2">Next</a>'
    )
    targets = await adapter.discover({"html": listing})
    assert targets[0].target == "https://example.test/jobs/1"
    assert (
        adapter.discover_next_page("https://example.test/jobs", listing)
        == "https://example.test/jobs?p=2"
    )
    detail = (
        '<h1>Engineer</h1><div class="company">ACME</div>'
        '<main>Hello <nav>menu</nav><div class="ad">ad</div>'
        "world description long enough</main>"
    )
    raw = await adapter.transform(targets[0], result(detail), "b", "local://x")
    assert (
        raw.title_raw == "Engineer"
        and "menu" not in (raw.full_text or "")
        and "ad" not in (raw.full_text or "")
    )


def test_html_yaml_validation():
    with pytest.raises(ValidationError):
        HTMLAdapterConfig.from_yaml("source_name: bad name")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"@type": "JobPosting", "title": "A", "description": "Desc"},
        [{"@type": "JobPosting", "title": "A", "description": "Desc"}],
        {
            "@graph": [
                {"@type": "Thing"},
                {"@type": "JobPosting", "title": "A", "description": "Desc"},
            ]
        },
    ],
)
async def test_generic_json_ld_shapes(payload):
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'
    raw = await GenericJobPostingAdapter("generic").transform(
        DiscoveredTarget(target="https://example.test/j"), result(html), "b", "local://x"
    )
    assert raw.title_raw == "A" and raw.structured_data["@type"] == "JobPosting"


@pytest.mark.asyncio
async def test_generic_fallback():
    raw = await GenericJobPostingAdapter("generic").transform(
        DiscoveredTarget(target="https://example.test/j"),
        result("<title>Role</title><main>A fallback job body</main>"),
        "b",
        "local://x",
    )
    assert raw.title_raw == "Role" and raw.full_text == "A fallback job body"


@pytest.mark.asyncio
async def test_boss_fixture_and_block_states():
    adapter = BossPublicPageAdapter("https://boss.test")
    targets = await adapter.discover(
        {"html": '<a class="job-card-left" data-job-id="1" href="/job/1">Role</a>'}
    )
    raw = await adapter.transform(
        targets[0],
        result(
            '<h1>人工智能工程师</h1><div class="company-info">'
            '<div class="name">示例科技</div></div>'
            '<div class="job-sec-text">负责机器学习平台研发</div>'
            '<div class="job-address">上海市浦东新区</div><span class="salary">20-30K</span>'
            '<span class="education">本科</span><span class="experience">3-5年</span>'
        ),
        "b",
        "local://x",
    )
    assert adapter.fetcher_type == "scrapling"
    assert adapter.build_fetch_request(targets[0]).fetcher_type == "scrapling"
    assert raw.title_raw == "人工智能工程师"
    assert raw.business_fields.company_name == "示例科技"
    assert raw.business_fields.salary_min_monthly == 20000
    assert raw.business_fields.salary_max_monthly == 30000
    assert raw.business_fields.education_required == "本科"
    assert raw.business_fields.experience_required == "3-5年"
    assert raw.business_fields.primary_category == "人工智能"
    with pytest.raises(CaptchaDetectedError):
        await adapter.discover({"html": "请完成验证码"})
    with pytest.raises(AdapterParseError):
        await adapter.transform(targets[0], result("<html>changed</html>"), "b", "local://x")
    with pytest.raises(AuthenticationRequiredError):
        await adapter.transform(
            targets[0],
            FetchResult(target=targets[0].target, status_code=401, body=b"login"),
            "b",
            "local://x",
        )
    with pytest.raises(AccessDeniedError):
        await adapter.transform(
            targets[0],
            FetchResult(target=targets[0].target, status_code=403, body=b"forbidden"),
            "b",
            "local://x",
        )


def zip_bytes(name: str, content: bytes, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


def test_file_zip_safety_and_registry():
    adapter = FileImportAdapter(max_uncompressed_bytes=20, max_ratio=2)
    with pytest.raises(AdapterParseError):
        adapter.safe_zip_members(zip_bytes("../escape.txt", b"x"))
    with pytest.raises(PayloadTooLargeError):
        adapter.safe_zip_members(zip_bytes("large.txt", b"x" * 100))
    registry = AdapterRegistry()
    registry.register(adapter)
    assert registry.get("file_import") is adapter
    with pytest.raises(ValueError):
        registry.register(adapter)
