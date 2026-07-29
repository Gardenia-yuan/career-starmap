import asyncio

from sqlalchemy import select

from app.core.database import SessionFactory, engine
from app.models import Base, DataSource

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
        source_name="shield_ai_public",
        display_name="Shield AI public careers (disabled)",
        source_type="html",
        base_url="https://jobs.lever.co/shieldai",
        adapter_name="configurable_html",
        enabled=False,
        robots_policy="respect",
        rate_limit_per_minute=30,
        max_concurrency=1,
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
        enabled=True,
        config={"paths": ["tests/sample_data/jobs.jsonl"], "allowed_root": "tests/sample_data"},
    ),
]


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
        await session.commit()
    print(f"Seed complete: {len(SOURCES)} source definitions (external demos disabled).")


if __name__ == "__main__":
    asyncio.run(main())
