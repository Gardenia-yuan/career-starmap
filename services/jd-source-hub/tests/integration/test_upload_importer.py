import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, DataSource, OutboxEvent, RawJobVersion, UploadBatch
from app.services.upload_importer import UploadImporter


@pytest.mark.asyncio
async def test_importer_resumes_after_a_committed_chunk_without_duplicates(
    tmp_path, monkeypatch
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'import.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    path = tmp_path / "jobs.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(
                {
                    "source_job_id": f"job-{index}",
                    "招聘岗位": "AI Agent 工程师",
                    "企业名称": "测试公司",
                    "职位描述": "负责智能体平台研发",
                },
                ensure_ascii=False,
            )
            for index in range(1201)
        )
        + "\n",
        encoding="utf-8",
    )
    async with factory() as session:
        source = DataSource(
            source_name="local_upload",
            display_name="本地上传",
            source_type="file",
            adapter_name="file_import",
            enabled=True,
        )
        session.add(source)
        await session.flush()
        upload = UploadBatch(
            id="upload-resume",
            source_id=source.id,
            filename=path.name,
            raw_payload_uri="local://raw/jobs.jsonl",
            file_sha256="dataset-sha",
            file_size_bytes=path.stat().st_size,
            status="queued",
        )
        session.add(upload)
        await session.commit()

    importer = UploadImporter(chunk_size=500)
    real_persist = importer.versioning.persist
    calls = 0

    async def fail_after_first_chunk(session, source_id, candidate):
        nonlocal calls
        calls += 1
        if calls == 501:
            raise RuntimeError("simulated worker loss")
        return await real_persist(session, source_id, candidate)

    monkeypatch.setattr(importer.versioning, "persist", fail_after_first_chunk)
    with pytest.raises(RuntimeError, match="simulated worker loss"):
        await importer.import_path(factory, "upload-resume", path)

    async with factory() as session:
        upload = await session.get(UploadBatch, "upload-resume")
        assert upload is not None and upload.processed_count == 500
        assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 500

    result = await UploadImporter(chunk_size=500).import_path(factory, "upload-resume", path)

    assert result == {
        "status": "completed",
        "processed_count": 1201,
        "accepted_count": 1201,
        "rejected_count": 0,
    }
    async with factory() as session:
        upload = await session.get(UploadBatch, "upload-resume")
        assert upload is not None
        assert upload.status == "completed"
        assert upload.processed_count == 1201
        assert upload.created_count == 1201
        assert upload.duplicate_count == 0
        assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 1201
        assert (
            await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "jd.collected")
            )
            == 1201
        )

    await engine.dispose()
