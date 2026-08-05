import json
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import get_object_storage
from app.core.database import get_session
from app.main import app
from app.models import Base, OutboxEvent, RawJobVersion, UploadBatch
from app.storage.local import LocalObjectStorage


@pytest.fixture
async def upload_client(tmp_path) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'upload.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_object_storage] = lambda: LocalObjectStorage(tmp_path / "raw")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, factory
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_uploads_multiple_rows_and_exposes_status(upload_client):
    client, factory = upload_client
    body = (
        "企业名称,招聘岗位,工作城市,职位描述,初级分类\n"
        "甲公司,AI 工程师,上海,负责模型研发,人工智能\n"
        "乙公司,IoT 工程师,深圳,负责设备研发,物联网\n"
        "坏数据,,北京,没有岗位名称,大数据\n"
    ).encode()

    response = await client.post(
        "/api/v1/uploads/jds",
        files={"file": ("jobs.csv", body, "text/csv")},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "completed"
    status = await client.get(payload["status_url"])
    assert status.status_code == 200
    assert status.json()["total_count"] == 3
    assert status.json()["accepted_count"] == 2
    assert status.json()["rejected_count"] == 1

    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UploadBatch)) == 1
        assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 2
        assert (
            await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "jd.collected")
            )
            == 2
        )
        versions = list((await session.scalars(select(RawJobVersion))).all())
        assert {version.source for version in versions} == {"local_upload"}


@pytest.mark.asyncio
async def test_upload_rejects_unsupported_file(upload_client):
    client, _ = upload_client
    response = await client.post(
        "/api/v1/uploads/jds",
        files={"file": ("jobs.exe", b"not allowed", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "unsupported upload type: .exe"


@pytest.mark.asyncio
async def test_uploads_ten_thousand_rows_with_provenance_and_operation_counts(upload_client):
    client, _ = upload_client
    rows = [
        json.dumps(
            {
                "source_job_id": f"job-{index}",
                "企业名称": "测试公司",
                "招聘岗位": "AI Agent 工程师",
                "职位描述": "负责智能体研发",
                "招聘发布日期": "2026-08-01",
            },
            ensure_ascii=False,
        )
        for index in range(9998)
    ]
    rows.append(rows[0])
    rows.append("not-json")
    body = ("\n".join(rows) + "\n").encode()

    response = await client.post(
        "/api/v1/uploads/jds",
        data={
            "dataset_name": "Licensed GitHub JD dataset",
            "source_url": "https://github.com/example/licensed-jds",
            "license_name": "CC-BY-4.0",
            "downloaded_at": "2026-08-05",
            "data_time_range": "2026",
            "notes": "competition evidence corpus",
        },
        files={"file": ("jobs.jsonl", body, "application/x-ndjson")},
    )

    assert response.status_code == 202
    status = (await client.get(response.json()["status_url"])).json()
    assert status["total_count"] == 10000
    assert status["accepted_count"] == 9999
    assert status["rejected_count"] == 1
    assert status["created_count"] == 9998
    assert status["updated_count"] == 0
    assert status["duplicate_count"] == 1
    assert status["dataset_metadata"]["license_name"] == "CC-BY-4.0"
    assert len(status["file_sha256"]) == 64

    report = await client.get(f"/api/v1/uploads/{status['upload_id']}/errors")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/csv")
    assert "10000" in report.text
    assert "坏数据" not in report.text
