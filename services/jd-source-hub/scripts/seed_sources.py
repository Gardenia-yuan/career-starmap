import asyncio
from typing import Any
from urllib.parse import quote_plus

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionFactory, engine
from app.models import Base, DataSource

settings = get_settings()
PUBLIC_SOURCES_ENABLED = settings.enable_public_sources
TREND_SOURCES_ENABLED = settings.enable_trend_sources
ASHBY_BOARD_NAME = settings.ashby_board_name.strip().strip("/")
ASHBY_COMPANY = settings.ashby_company.strip() or None
BOSS_PUBLIC_URL = settings.boss_public_url.strip()
BOSS_KEYWORDS = [value.strip() for value in settings.boss_keywords.split(",") if value.strip()]
BOSS_CITY = settings.boss_city.strip() or None
BOSS_ENABLED = settings.enable_boss_live and bool(BOSS_PUBLIC_URL)

INDUSTRY_DISCOVERY_TERMS = [
    "ai",
    "artificial intelligence",
    "machine learning",
    "deep learning",
    "data engineer",
    "data platform",
    "big data",
    "intelligent system",
    "robot",
    "autonomous",
    "embedded",
    "iot",
    "computer vision",
    "人工智能",
    "大模型",
    "大数据",
    "智能系统",
    "物联网",
    "机器人",
]

github_query = quote_plus(
    '"machine learning" OR "big data" OR "intelligent system" OR iot in:name,description,topics'
)
arxiv_query = quote_plus(
    'all:"machine learning" OR all:"big data" OR all:"intelligent system" OR all:iot'
)

SOURCES: list[dict[str, Any]] = [
    dict(
        source_name="figure_ai_greenhouse_public",
        display_name="Figure AI public Greenhouse postings",
        source_type="api",
        data_kind="jd",
        base_url="https://boards-api.greenhouse.io/v1/boards/figureai/jobs",
        adapter_name="greenhouse",
        adapter_version="2.0",
        enabled=PUBLIC_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=2,
        crawl_interval_seconds=86400,
        config={
            "api_url": "https://boards-api.greenhouse.io/v1/boards/figureai/jobs",
            "company": "Figure AI",
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 200,
        },
    ),
    dict(
        source_name="rivr_lever_public",
        display_name="Amazon RIVR public Lever postings",
        source_type="api",
        data_kind="jd",
        base_url="https://api.lever.co/v0/postings/rivr?mode=json",
        adapter_name="lever",
        adapter_version="2.0",
        enabled=PUBLIC_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=2,
        crawl_interval_seconds=86400,
        config={
            "api_url": "https://api.lever.co/v0/postings/rivr",
            "team": "Amazon RIVR",
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 100,
        },
    ),
    dict(
        source_name="field_ai_lever_public",
        display_name="Field AI public Lever postings",
        source_type="api",
        data_kind="jd",
        base_url="https://api.lever.co/v0/postings/field-ai?mode=json",
        adapter_name="lever",
        adapter_version="2.0",
        enabled=PUBLIC_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=2,
        crawl_interval_seconds=86400,
        config={
            "api_url": "https://api.lever.co/v0/postings/field-ai",
            "team": "Field AI",
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 100,
        },
    ),
    dict(
        source_name="ashby_configured_public",
        display_name="Configured public Ashby board",
        source_type="api",
        data_kind="jd",
        base_url=(
            f"https://api.ashbyhq.com/posting-api/job-board/{ASHBY_BOARD_NAME}"
            if ASHBY_BOARD_NAME
            else None
        ),
        adapter_name="ashby",
        adapter_version="2.0",
        enabled=PUBLIC_SOURCES_ENABLED and bool(ASHBY_BOARD_NAME),
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=2,
        crawl_interval_seconds=86400,
        config={
            "api_url": (
                f"https://api.ashbyhq.com/posting-api/job-board/{ASHBY_BOARD_NAME}"
                if ASHBY_BOARD_NAME
                else ""
            ),
            "company": ASHBY_COMPANY,
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 200,
        },
    ),
    dict(
        source_name="boss_public",
        display_name="BOSS 直聘授权公开页面",
        source_type="html",
        data_kind="jd",
        base_url=BOSS_PUBLIC_URL or None,
        adapter_name="boss_public",
        adapter_version="2.0",
        enabled=BOSS_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=10,
        max_concurrency=1,
        crawl_interval_seconds=86400,
        config={
            "keywords": BOSS_KEYWORDS,
            "city": BOSS_CITY,
            "max_pages": 1,
            "max_targets_per_run": 50,
        },
    ),
    dict(
        source_name="local_upload",
        display_name="本地文件上传",
        source_type="file",
        data_kind="jd",
        adapter_name="file_import",
        adapter_version="2.0",
        enabled=True,
        config={},
    ),
    dict(
        source_name="github",
        display_name="GitHub repository search signals",
        source_type="api",
        data_kind="trend_signal",
        base_url=(
            f"https://api.github.com/search/repositories?q={github_query}"
            "&sort=updated&order=desc&per_page=50"
        ),
        adapter_name="github_search",
        enabled=TREND_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=10,
        max_concurrency=1,
        crawl_interval_seconds=21600,
        config={"max_targets_per_run": 50},
    ),
    dict(
        source_name="arxiv",
        display_name="arXiv paper signals",
        source_type="api",
        data_kind="trend_signal",
        base_url=(
            f"https://export.arxiv.org/api/query?search_query={arxiv_query}"
            "&start=0&max_results=50&sortBy=lastUpdatedDate&sortOrder=descending"
        ),
        adapter_name="arxiv",
        enabled=TREND_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=20,
        max_concurrency=1,
        crawl_interval_seconds=21600,
        config={"max_targets_per_run": 50},
    ),
    dict(
        source_name="openalex",
        display_name="OpenAlex paper signals",
        source_type="api",
        data_kind="trend_signal",
        base_url=(
            "https://api.openalex.org/works?search=machine%20learning%20big%20data%20"
            "intelligent%20systems%20iot&sort=updated_date:desc&per_page=50"
        ),
        adapter_name="openalex",
        enabled=TREND_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=10,
        max_concurrency=1,
        crawl_interval_seconds=21600,
        config={"max_targets_per_run": 50},
    ),
]

MANAGED_SOURCE_NAMES = {item["source_name"] for item in SOURCES}


async def main() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionFactory() as session:
        for data in SOURCES:
            existing = await session.scalar(
                select(DataSource).where(DataSource.source_name == data["source_name"])
            )
            if existing is None:
                session.add(DataSource(**data))
                continue
            for key, value in data.items():
                setattr(existing, key, value)
        await session.commit()
    print(
        f"Seed complete: {len(SOURCES)} approved source definitions; "
        f"public={PUBLIC_SOURCES_ENABLED}, trends={TREND_SOURCES_ENABLED}, "
        f"boss={BOSS_ENABLED}."
    )


if __name__ == "__main__":
    asyncio.run(main())
