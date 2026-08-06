from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.adapters.common import make_candidate
from app.core.database import get_session
from app.main import app
from app.models import Base, DataSource
from app.services.versioning import VersioningService


@pytest.fixture
async def jd_client(tmp_path) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'feeds.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        greenhouse = DataSource(
            source_name="greenhouse_demo",
            display_name="Greenhouse Demo",
            source_type="api",
            adapter_name="greenhouse",
            data_kind="jd",
        )
        lever = DataSource(
            source_name="lever_demo",
            display_name="Lever Demo",
            source_type="api",
            adapter_name="lever",
            data_kind="jd",
        )
        session.add_all([greenhouse, lever])
        await session.flush()
        service = VersioningService()
        common = {
            "source_type": "api",
            "batch_id": "batch",
            "adapter_version": "2.0",
            "raw_payload_uri": "local://raw",
        }
        first = make_candidate(
            **common,
            source_name="greenhouse_demo",
            source_job_id="gh-1",
            source_url="https://example.test/gh-1",
            title="Machine Learning Engineer",
            company="甲公司",
            location="上海市浦东新区",
            full_text="研发机器学习平台 v1",
            matched_categories=["人工智能"],
            business_fields={
                "job_keyword": "machine learning",
                "company_name": "甲公司",
                "job_title": "Machine Learning Engineer",
                "work_city": "上海",
                "work_district": "浦东新区",
                "job_description": "研发机器学习平台 v1",
                "primary_category": "人工智能",
                "work_location": "上海市浦东新区",
                "published_date": "2026-08-01",
                "source": "greenhouse_demo",
            },
        )
        await service.persist(session, greenhouse.id, first)
        await service.persist(
            session,
            greenhouse.id,
            first.model_copy(
                update={
                    "content_hash": "f" * 64,
                    "full_text": "研发机器学习平台 v2",
                    "business_fields": first.business_fields.model_copy(
                        update={"job_description": "研发机器学习平台 v2"}
                    ),
                }
            ),
        )
        await service.persist(
            session,
            lever.id,
            make_candidate(
                **common,
                source_name="lever_demo",
                source_job_id="lv-1",
                source_url="https://example.test/lv-1",
                title="IoT Engineer",
                company="乙公司",
                location="深圳",
                full_text="研发物联网设备",
                business_fields={
                    "job_keyword": "iot",
                    "company_name": "乙公司",
                    "job_title": "IoT Engineer",
                    "work_city": "深圳",
                    "job_description": "研发物联网设备",
                    "primary_category": "物联网",
                    "work_location": "深圳",
                    "published_date": "2025-01-02",
                    "source": "lever_demo",
                },
            ),
        )
        await session.commit()

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_jd_latest_history_filters_and_detail(jd_client):
    latest = await jd_client.get("/api/v1/jds")
    assert latest.status_code == 200
    assert latest.json()["total"] == 2
    assert len(latest.json()["items"][0].keys()) == 21
    assert latest.json()["items"][0]["_meta"]["version_number"] in {1, 2}

    history = await jd_client.get("/api/v1/jds?include_history=true")
    assert history.json()["total"] == 3
    filtered = await jd_client.get(
        "/api/v1/jds?source=greenhouse_demo&keyword=learning&primary_category=人工智能"
        "&city=上海&published_year=2026"
    )
    assert filtered.json()["total"] == 1
    record_id = filtered.json()["items"][0]["_meta"]["record_id"]
    detail = await jd_client.get(f"/api/v1/jds/{record_id}?field_style=zh")
    assert detail.status_code == 200
    assert detail.json()["企业名称"] == "甲公司"
    assert detail.json()["招聘岗位"] == "Machine Learning Engineer"
    assert detail.json()["招聘结束日期"] is None
    assert len([key for key in detail.json() if key != "_meta"]) == 20


@pytest.mark.asyncio
async def test_per_source_feed_cannot_be_overridden_and_exports_are_stable(jd_client):
    feed = await jd_client.get("/api/v1/feeds/greenhouse/jds?source=lever_demo&field_style=zh")
    assert feed.status_code == 200
    assert feed.json()["total"] == 1
    assert feed.json()["items"][0]["来源"] == "greenhouse_demo"

    csv_response = await jd_client.get(
        "/api/v1/jds/export?format=csv&field_style=zh&source=greenhouse_demo"
    )
    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert (
        csv_response.content.decode("utf-8-sig")
        .splitlines()[0]
        .startswith("岗位关键词,企业名称,招聘岗位")
    )
    jsonl = await jd_client.get("/api/v1/jds/export?format=jsonl&source=lever_demo")
    assert jsonl.status_code == 200
    assert len(jsonl.text.splitlines()) == 1
