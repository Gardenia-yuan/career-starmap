import asyncio
import os

from sqlalchemy import select

from app.core.database import SessionFactory, engine
from app.models import Base, DataSource

PUBLIC_SOURCES_ENABLED = os.getenv("ENABLE_PUBLIC_SOURCES", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
INDUSTRY_DISCOVERY_TERMS = [
    "ai",
    "artificial intelligence",
    "machine learning",
    "deep learning",
    "data engineer",
    "data platform",
    "big data",
    "robot",
    "autonomy",
    "autonomous",
    "embedded",
    "iot",
    "perception",
    "computer vision",
    "智能",
    "算法",
    "大数据",
    "物联网",
    "机器人",
]

SOURCES = [
    dict(
        source_name="greenhouse_demo",
        display_name="Greenhouse Demo",
        source_type="api",
        adapter_name="greenhouse",
        enabled=False,
        config={},
    ),
    dict(
        source_name="lever_demo",
        display_name="Lever Demo",
        source_type="api",
        adapter_name="lever",
        enabled=False,
        config={},
    ),
    dict(
        source_name="configurable_html_demo",
        display_name="HTML Fixture Demo",
        source_type="html",
        adapter_name="configurable_html",
        enabled=False,
        config={},
    ),
    dict(
        source_name="figure_ai_greenhouse_public",
        display_name="Figure AI public Greenhouse postings",
        source_type="api",
        base_url="https://boards-api.greenhouse.io/v1/boards/figureai/jobs",
        adapter_name="greenhouse",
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
        source_name="shield_ai_public",
        display_name="Shield AI public careers",
        source_type="html",
        base_url="https://jobs.lever.co/shieldai",
        adapter_name="configurable_html",
        enabled=PUBLIC_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=1,
        crawl_interval_seconds=86400,
        config={
            "fetcher_type": "scrapling",
            "default_company": "Shield AI",
            "list_page": {
                "url": "https://jobs.lever.co/shieldai",
                "job_link_selectors": ["a.posting-title"],
            },
            "pagination": {"max_pages": 1},
            "detail_page": {
                "title": [".posting-headline h2", "h2"],
                "location": [".posting-categories .location"],
                "salary": [".salary-range"],
                "description": [".posting-page .content", ".posting"],
            },
            "remove": [".postings-btn-wrapper", ".application-form"],
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 100,
        },
    ),
    dict(
        source_name="rivr_lever_public",
        display_name="Amazon RIVR public Lever postings",
        source_type="api",
        base_url="https://api.lever.co/v0/postings/rivr?mode=json",
        adapter_name="lever",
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
        base_url="https://api.lever.co/v0/postings/field-ai?mode=json",
        adapter_name="lever",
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
        source_name="burro_lever_public",
        display_name="Burro public Lever postings",
        source_type="api",
        base_url="https://api.lever.co/v0/postings/Burro?mode=json",
        adapter_name="lever",
        enabled=PUBLIC_SOURCES_ENABLED,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=2,
        crawl_interval_seconds=86400,
        config={
            "api_url": "https://api.lever.co/v0/postings/Burro",
            "team": "Burro",
            "discovery_include_terms": INDUSTRY_DISCOVERY_TERMS,
            "max_targets_per_run": 100,
        },
    ),
    dict(
        source_name="generic_json_ld_demo",
        display_name="JSON-LD Fixture Demo",
        source_type="html",
        adapter_name="generic_job_posting",
        enabled=False,
        config={"urls": ["tests/fixtures/job_posting.html"]},
    ),
    dict(
        source_name="boss_public",
        display_name="BOSS Public (disabled)",
        source_type="browser",
        adapter_name="boss_public",
        enabled=False,
        config={"keywords": [], "city": None, "max_pages": 1},
    ),
    dict(
        source_name="file_import_demo",
        display_name="File Fixture Demo",
        source_type="file",
        adapter_name="file_import",
        enabled=False,
        config={"paths": ["tests/sample_data/jobs.jsonl"], "allowed_root": "tests/sample_data"},
    ),
]
PUBLIC_SOURCE_NAMES = {
    "figure_ai_greenhouse_public",
    "shield_ai_public",
    "rivr_lever_public",
    "field_ai_lever_public",
    "burro_lever_public",
}


async def main() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionFactory() as session:
        for data in SOURCES:
            existing = await session.scalar(
                select(DataSource).where(DataSource.source_name == data["source_name"])
            )
            if existing is None:
                seed_data = dict(data)
                if data["source_name"] in PUBLIC_SOURCE_NAMES:
                    seed_data["config"] = {
                        **data.get("config", {}),
                        "_public_seed_armed": PUBLIC_SOURCES_ENABLED,
                    }
                session.add(DataSource(**seed_data))
            elif data["source_name"] in PUBLIC_SOURCE_NAMES:
                config = dict(existing.config or {})
                armed = bool(config.get("_public_seed_armed"))
                if not PUBLIC_SOURCES_ENABLED:
                    existing.enabled = False
                    config["_public_seed_armed"] = False
                elif not armed:
                    existing.enabled = True
                    config["_public_seed_armed"] = True
                existing.config = config
        await session.commit()
    print(
        f"Seed complete: {len(SOURCES)} source definitions "
        f"(public continuous sources enabled={PUBLIC_SOURCES_ENABLED})."
    )


if __name__ == "__main__":
    asyncio.run(main())
