import hashlib
import io
import json
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import TaskDispatcher, get_object_storage, get_task_dispatcher
from app.api.v1 import uploads as uploads_api
from app.core.config import get_settings
from app.core.database import get_session
from app.main import app
from app.models import Base, OutboxEvent, RawJobVersion, UploadBatch
from app.storage.local import LocalObjectStorage


class RecordingDispatcher(TaskDispatcher):
    def __init__(self) -> None:
        self.upload_ids: list[str] = []

    def import_upload(self, upload_id: str) -> str:
        self.upload_ids.append(upload_id)
        return f"test-import-{upload_id}"


@pytest.fixture
async def upload_client(
    tmp_path,
) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker, RecordingDispatcher]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'upload.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_object_storage] = lambda: LocalObjectStorage(tmp_path / "raw")
    dispatcher = RecordingDispatcher()
    app.dependency_overrides[get_task_dispatcher] = lambda: dispatcher
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, factory, dispatcher
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_uploads_multiple_rows_and_exposes_status(upload_client):
    client, factory, dispatcher = upload_client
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
    assert payload["status"] == "queued"
    assert payload["queue_task_id"] == f"test-import-{payload['upload_id']}"
    assert dispatcher.upload_ids == [payload["upload_id"]]
    status = await client.get(payload["status_url"])
    assert status.status_code == 200
    assert status.json()["total_count"] == 0
    assert status.json()["file_size_bytes"] == len(body)

    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UploadBatch)) == 1
        assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 0
        assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


@pytest.mark.asyncio
async def test_upload_rejects_unsupported_file(upload_client):
    client, _, _ = upload_client
    response = await client.post(
        "/api/v1/uploads/jds",
        files={"file": ("jobs.exe", b"not allowed", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "unsupported upload type: .exe"


@pytest.mark.asyncio
async def test_uploads_ten_thousand_rows_with_provenance_and_operation_counts(upload_client):
    client, _, dispatcher = upload_client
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
    assert status["status"] == "queued"
    assert status["total_count"] == 0
    assert status["file_size_bytes"] == len(body)
    assert status["dataset_metadata"]["license_name"] == "CC-BY-4.0"
    assert status["file_sha256"] == hashlib.sha256(body).hexdigest()
    assert dispatcher.upload_ids == [status["upload_id"]]

    report = await client.get(f"/api/v1/uploads/{status['upload_id']}/errors")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/csv")
    assert report.text.lstrip("\ufeff").strip() == "row,error"


class RecordingUpload:
    def __init__(self, body: bytes) -> None:
        self.file = io.BytesIO(body)
        self.read_sizes: list[int] = []

    async def read(self, size: int) -> bytes:
        self.read_sizes.append(size)
        return self.file.read(size)

    async def seek(self, offset: int) -> None:
        self.file.seek(offset)


@pytest.mark.asyncio
async def test_upload_scan_uses_only_explicit_bounded_reads() -> None:
    upload = RecordingUpload(b"123456789")

    size, digest = await uploads_api.scan_upload(upload, max_bytes=20, chunk_size=4)

    assert size == 9
    assert digest == hashlib.sha256(b"123456789").hexdigest()
    assert upload.read_sizes == [4, 4, 4]
    assert upload.file.tell() == 0


@pytest.mark.asyncio
async def test_upload_enforces_large_and_buffered_format_limits(upload_client) -> None:
    client, factory, dispatcher = upload_client
    settings = get_settings()
    original = (
        settings.upload_max_bytes,
        settings.upload_buffered_max_bytes,
        settings.upload_stream_chunk_bytes,
    )
    settings.upload_max_bytes = 10
    settings.upload_buffered_max_bytes = 5
    settings.upload_stream_chunk_bytes = 4
    try:
        csv_response = await client.post(
            "/api/v1/uploads/jds",
            files={"file": ("jobs.csv", b"x" * 11, "text/csv")},
        )
        json_response = await client.post(
            "/api/v1/uploads/jds",
            files={"file": ("jobs.json", b"x" * 6, "application/json")},
        )
    finally:
        (
            settings.upload_max_bytes,
            settings.upload_buffered_max_bytes,
            settings.upload_stream_chunk_bytes,
        ) = original

    assert csv_response.status_code == 413
    assert json_response.status_code == 413
    assert dispatcher.upload_ids == []
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UploadBatch)) == 0


@pytest.mark.asyncio
async def test_csv_upload_accepts_more_than_the_legacy_25_mib_limit(upload_client) -> None:
    client, _, dispatcher = upload_client
    body = b"job_title\n" + (b"x" * (26 * 1024 * 1024))

    response = await client.post(
        "/api/v1/uploads/jds",
        files={"file": ("large-jobs.csv", body, "text/csv")},
    )

    assert response.status_code == 202
    status_response = await client.get(response.json()["status_url"])
    assert status_response.json()["file_size_bytes"] == len(body)
    assert dispatcher.upload_ids == [response.json()["upload_id"]]


async def _stage_upload(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/api/v1/uploads/jds",
        files={
            "file": (
                "jobs.csv",
                "招聘岗位\nAI Agent 工程师\n".encode(),
                "text/csv",
            )
        },
    )
    assert response.status_code == 202
    return str(response.json()["upload_id"])


@pytest.mark.asyncio
async def test_retry_failed_upload_dispatches_a_new_task(upload_client) -> None:
    client, factory, dispatcher = upload_client
    upload_id = await _stage_upload(client)
    async with factory() as session:
        upload = await session.get(UploadBatch, upload_id)
        assert upload is not None
        upload.status = "failed"
        upload.error_summary = "simulated failure"
        await session.commit()
    dispatcher.upload_ids.clear()

    response = await client.post(f"/api/v1/uploads/{upload_id}/retry")

    assert response.status_code == 202
    assert response.json() == {
        "upload_id": upload_id,
        "status": "queued",
        "queue_task_id": f"test-import-{upload_id}",
        "status_url": f"/api/v1/uploads/{upload_id}",
    }
    assert dispatcher.upload_ids == [upload_id]
    async with factory() as session:
        upload = await session.get(UploadBatch, upload_id)
        assert upload is not None
        assert upload.status == "queued"
        assert upload.error_summary is None
        assert upload.finished_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("active_status", ["queued", "processing"])
async def test_retry_rejects_an_active_upload(upload_client, active_status: str) -> None:
    client, factory, dispatcher = upload_client
    upload_id = await _stage_upload(client)
    async with factory() as session:
        upload = await session.get(UploadBatch, upload_id)
        assert upload is not None
        upload.status = active_status
        await session.commit()
    dispatcher.upload_ids.clear()

    response = await client.post(f"/api/v1/uploads/{upload_id}/retry")

    assert response.status_code == 409
    assert response.json()["detail"] == f"upload is already {active_status}"
    assert dispatcher.upload_ids == []


@pytest.mark.asyncio
async def test_retry_completed_upload_is_idempotent(upload_client) -> None:
    client, factory, dispatcher = upload_client
    upload_id = await _stage_upload(client)
    async with factory() as session:
        upload = await session.get(UploadBatch, upload_id)
        assert upload is not None
        upload.status = "completed"
        await session.commit()
    dispatcher.upload_ids.clear()

    response = await client.post(f"/api/v1/uploads/{upload_id}/retry")

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert dispatcher.upload_ids == []
