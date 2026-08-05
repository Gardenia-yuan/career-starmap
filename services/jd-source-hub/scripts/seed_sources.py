import asyncio
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote_plus

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.board_registry import BoardRegistry
from app.core.config import Settings, get_settings
from app.core.database import SessionFactory, engine
from app.models import Base, DataSource


def _trend_sources(settings: Settings) -> list[dict[str, Any]]:
    github_query = quote_plus(
        '"machine learning" OR "big data" OR "intelligent system" OR iot '
        "in:name,description,topics"
    )
    arxiv_query = quote_plus(
        'all:"machine learning" OR all:"big data" OR all:"intelligent system" OR all:iot'
    )
    enabled = settings.enable_trend_sources
    return [
        {
            "source_name": "github",
            "display_name": "GitHub repository search signals",
            "source_type": "api",
            "data_kind": "trend_signal",
            "base_url": (
                f"https://api.github.com/search/repositories?q={github_query}"
                "&sort=updated&order=desc&per_page=50"
            ),
            "adapter_name": "github_search",
            "enabled": enabled,
            "robots_policy": "respect",
            "rate_limit_per_minute": 10,
            "max_concurrency": 1,
            "crawl_interval_seconds": 21600,
            "config": {"max_targets_per_run": 50},
        },
        {
            "source_name": "arxiv",
            "display_name": "arXiv paper signals",
            "source_type": "api",
            "data_kind": "trend_signal",
            "base_url": (
                f"https://export.arxiv.org/api/query?search_query={arxiv_query}"
                "&start=0&max_results=50&sortBy=lastUpdatedDate&sortOrder=descending"
            ),
            "adapter_name": "arxiv",
            "enabled": enabled,
            "robots_policy": "respect",
            "rate_limit_per_minute": 20,
            "max_concurrency": 1,
            "crawl_interval_seconds": 21600,
            "config": {"max_targets_per_run": 50},
        },
        {
            "source_name": "openalex",
            "display_name": "OpenAlex paper signals",
            "source_type": "api",
            "data_kind": "trend_signal",
            "base_url": (
                "https://api.openalex.org/works?search=machine%20learning%20big%20data%20"
                "intelligent%20systems%20iot&sort=updated_date:desc&per_page=50"
            ),
            "adapter_name": "openalex",
            "enabled": enabled,
            "robots_policy": "respect",
            "rate_limit_per_minute": 10,
            "max_concurrency": 1,
            "crawl_interval_seconds": 21600,
            "config": {"max_targets_per_run": 50},
        },
    ]


def _local_and_boss_sources(settings: Settings) -> list[dict[str, Any]]:
    public_url = settings.boss_public_url.strip()
    keywords = [value.strip() for value in settings.boss_keywords.split(",") if value.strip()]
    return [
        {
            "source_name": "boss_public",
            "display_name": "BOSS 直聘授权公开页面",
            "source_type": "html",
            "data_kind": "jd",
            "base_url": public_url or None,
            "adapter_name": "boss_public",
            "adapter_version": "2.0",
            "enabled": settings.enable_boss_live and bool(public_url),
            "robots_policy": "respect",
            "rate_limit_per_minute": 10,
            "max_concurrency": 1,
            "crawl_interval_seconds": 86400,
            "config": {
                "keywords": keywords,
                "city": settings.boss_city.strip() or None,
                "max_pages": 1,
                "max_targets_per_run": 50,
            },
        },
        {
            "source_name": "local_upload",
            "display_name": "本地文件上传",
            "source_type": "file",
            "data_kind": "jd",
            "adapter_name": "file_import",
            "adapter_version": "2.0",
            "enabled": True,
            "config": {},
        },
    ]


def build_managed_sources(settings: Settings) -> list[dict[str, Any]]:
    registry = BoardRegistry.load(settings.jd_board_registry_path)
    board_sources = [board.to_source_dict() for board in registry.boards]
    for source in board_sources:
        source["enabled"] = bool(source["enabled"] and settings.enable_public_sources)
        if source["source_name"] == "ashby_configured_public" and settings.ashby_board_name.strip():
            board = settings.ashby_board_name.strip().strip("/")
            url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
            source["base_url"] = url
            source["config"]["api_url"] = url
            source["config"]["company"] = settings.ashby_company.strip() or source["config"][
                "company"
            ]
    return board_sources + _local_and_boss_sources(settings) + _trend_sources(settings)


async def seed_sources(
    session: AsyncSession, sources: Sequence[dict[str, Any]]
) -> None:
    for data in sources:
        existing = await session.scalar(
            select(DataSource).where(DataSource.source_name == data["source_name"])
        )
        if existing is None:
            session.add(DataSource(**data))
            continue
        for key, value in data.items():
            setattr(existing, key, value)
    await session.flush()


settings = get_settings()
SOURCES = build_managed_sources(settings)
MANAGED_SOURCE_NAMES = {item["source_name"] for item in SOURCES}


async def main() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionFactory() as session:
        await seed_sources(session, SOURCES)
        await session.commit()
    print(
        f"Seed complete: {len(SOURCES)} approved source definitions; "
        f"public={settings.enable_public_sources}, trends={settings.enable_trend_sources}, "
        f"boss={settings.enable_boss_live and bool(settings.boss_public_url.strip())}."
    )


if __name__ == "__main__":
    asyncio.run(main())
