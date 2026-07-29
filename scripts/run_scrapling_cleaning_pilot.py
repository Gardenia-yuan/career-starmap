#!/usr/bin/env python3
# ruff: noqa: E402
"""Collect a tiny public JD sample with Scrapling and run existing cleaning.

This is an explicit, auditable pilot rather than a scheduler. It reads only
public pages, respects robots.txt, stores raw HTML locally, creates immutable
Source Hub versions/outbox rows, and then invokes the root cleaning bridge.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
SOURCE_HUB = ROOT / "services" / "jd-source-hub"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SOURCE_HUB))

from app.adapters.base import FetchRequest
from app.adapters.configurable_html import (
    ConfigurableHTMLAdapter,
    HTMLAdapterConfig,
)
from app.fetchers.scrapling import ScraplingFetcher
from app.models import Base, DataSource, OutboxEvent, RawJob, RawJobVersion
from app.services.collection import CollectionService
from app.storage.local import LocalObjectStorage

from src.integration.source_hub_cleaning import (
    SourceHubCleaningBridge,
    classify_industry_scope,
)

DEFAULT_URL = "https://jobs.lever.co/shieldai"


def adapter_for(url: str) -> ConfigurableHTMLAdapter:
    return ConfigurableHTMLAdapter(
        HTMLAdapterConfig.model_validate(
            {
                "source_name": "shield_ai_public",
                "fetcher_type": "scrapling",
                "default_company": "Shield AI",
                "list_page": {
                    "url": url,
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
            }
        )
    )


def export_candidate(
    source: DataSource,
    raw_job: RawJob,
    version: RawJobVersion,
) -> dict[str, Any]:
    return {
        "source_name": source.source_name,
        "source_type": source.source_type,
        "source_job_id": raw_job.source_job_id,
        "source_url": raw_job.source_url,
        "fetched_at": version.fetched_at.isoformat(),
        "fetch_batch_id": "scrapling-public-pilot",
        "adapter_version": version.adapter_version,
        "fetch_status": version.fetch_status,
        "title_raw": version.title_raw,
        "company_raw": version.company_raw,
        "location_raw": version.location_raw,
        "salary_raw": version.salary_raw,
        "publish_time_raw": version.publish_time_raw,
        "full_text": version.full_text,
        "raw_payload_uri": version.raw_payload_uri,
        "sections": version.sections,
        "structured_data": version.structured_data,
        "identity_hash": raw_job.identity_hash,
        "content_hash": version.content_hash,
        "missing_fields": version.missing_fields,
        "fetch_warnings": version.fetch_warnings,
    }


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            for record in records
        ),
        encoding="utf-8",
    )


async def collect(args: argparse.Namespace) -> dict[str, Any]:
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    fetcher = ScraplingFetcher(
        rate_limit_per_minute=args.rate_limit,
        max_concurrency=1,
        max_retries=1,
    )
    adapter = adapter_for(args.url)
    listing = await fetcher.fetch(FetchRequest(url=args.url, fetcher_type="scrapling"))
    targets = await adapter.discover(
        {
            "html": listing.body.decode("utf-8", errors="replace"),
            "url": listing.final_url or args.url,
        }
    )
    scoped_targets = [
        target
        for target in targets
        if classify_industry_scope(str(target.metadata.get("listing_title") or ""), "")[
            "accepted"
        ]
    ][: args.limit]
    if not scoped_targets:
        raise RuntimeError("public listing contained no in-scope jobs")

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    batch_id = f"pilot-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    wrappers: list[dict[str, Any]] = []
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            source = DataSource(
                source_name=adapter.source_name,
                display_name="Shield AI public careers pilot",
                source_type="html",
                base_url=args.url,
                adapter_name="configurable_html",
                enabled=True,
                rate_limit_per_minute=args.rate_limit,
                max_concurrency=1,
                robots_policy="respect",
                config={"fetcher_type": "scrapling"},
            )
            session.add(source)
            await session.flush()
            service = CollectionService(
                LocalObjectStorage(output / "raw"),
                {"scrapling": fetcher},
            )
            for target in scoped_targets:
                persisted = await service.process_target(
                    session,
                    source.id,
                    adapter,
                    target,
                    batch_id,
                )
                await session.commit()
                raw_job = await session.get(RawJob, persisted.raw_job_id)
                version = await session.get(RawJobVersion, persisted.version_id)
                assert raw_job is not None and version is not None
                wrappers.append(
                    {
                        "candidate": export_candidate(source, raw_job, version),
                        "persisted": persisted.model_dump(mode="json"),
                    }
                )
            outbox_count = int(
                await session.scalar(select(func.count(OutboxEvent.id))) or 0
            )
    finally:
        await engine.dispose()

    cleaning = SourceHubCleaningBridge().normalize_batch(wrappers)
    write_jsonl(output / "candidates.jsonl", wrappers)
    write_jsonl(output / "normalized_jds.jsonl", cleaning["records"])
    write_jsonl(output / "rejected.jsonl", cleaning["rejected"])
    manifest = {
        "schema_version": "1.0",
        "run_at": datetime.now(UTC).isoformat(),
        "source": args.url,
        "robots_policy": "respect",
        "transport": "scrapling",
        "listing_count": len(targets),
        "selected_count": len(scoped_targets),
        "persisted_versions": len(wrappers),
        "outbox_events_created": outbox_count,
        "cleaning": {
            key: value
            for key, value in cleaning.items()
            if key not in {"records", "rejected"}
        },
        "titles": [record["candidate"]["title_raw"] for record in wrappers],
        "urls": [record["candidate"]["source_url"] for record in wrappers],
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="公开 Scrapling → Source Hub → 清洗小样本"
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--limit", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--rate-limit", type=int, default=30)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "runtime" / "source_pilot",
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(collect(args)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
