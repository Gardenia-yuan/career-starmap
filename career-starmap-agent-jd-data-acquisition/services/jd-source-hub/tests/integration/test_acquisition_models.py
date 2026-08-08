from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.adapters.common import make_candidate
from app.models import (
    DataSource,
    OutboxEvent,
    RawJobVersion,
    TrendSignal,
    TrendSignalVersion,
    UploadBatch,
)
from app.services.outbox import RedisStreamPublisher
from app.services.versioning import VersioningService


class FakeRedis:
    def __init__(self):
        self.messages = []

    async def xadd(self, stream, fields):
        self.messages.append((stream, fields))
        return "1-0"


@pytest.mark.asyncio
async def test_persists_twenty_field_contract_and_collected_event(session):
    source = DataSource(
        source_name="ashby_demo",
        display_name="Ashby Demo",
        source_type="api",
        adapter_name="ashby",
        data_kind="jd",
    )
    session.add(source)
    await session.flush()
    candidate = make_candidate(
        source_name="ashby",
        source_type="api",
        batch_id="batch-1",
        adapter_version="2.0",
        source_job_id="job-1",
        source_url="https://jobs.example.test/job-1",
        raw_payload_uri="local://raw/job-1",
        title="Machine Learning Engineer",
        company="ACME",
        location="上海市浦东新区",
        full_text="Build models",
        salary_currency="CNY",
        salary_interval="year",
        matched_categories=["人工智能"],
        business_fields={
            "job_keyword": "machine learning",
            "company_name": "ACME",
            "job_title": "Machine Learning Engineer",
            "work_city": "上海",
            "work_district": "浦东新区",
            "salary_min_monthly": 20000,
            "salary_max_monthly": 30000,
            "job_description": "Build models",
            "education_required": "本科",
            "experience_required": "3年",
            "headcount": 2,
            "recruitment_type": "全职",
            "primary_category": "人工智能",
            "company_location": "上海",
            "work_location": "上海市浦东新区",
            "published_date": "2026-08-01",
            "closing_date": "2026-09-01",
            "source": "ashby",
        },
    )

    persisted = await VersioningService().persist(session, source.id, candidate)
    await session.commit()

    version = await session.get(RawJobVersion, persisted.version_id)
    assert version is not None
    assert version.job_keyword == "machine learning"
    assert version.company_name == "ACME"
    assert version.salary_min_monthly == 20000
    assert version.primary_category == "人工智能"
    assert version.published_year == 2026
    assert version.salary_currency == "CNY"
    assert version.matched_categories == ["人工智能"]

    event = await session.scalar(
        select(OutboxEvent).where(OutboxEvent.event_type == "jd.collected")
    )
    assert event is not None
    assert event.stream_name == "jd.collected.events"
    assert event.payload == {
        "event_id": event.event_id,
        "event_type": "jd.collected",
        "schema_version": "2.0",
        "record_id": version.id,
        "raw_job_id": persisted.raw_job_id,
        "source_name": "ashby",
        "version_number": 1,
        "fetched_at": candidate.fetched_at.isoformat(),
    }


@pytest.mark.asyncio
async def test_support_models_and_per_event_stream_routing(session):
    source = DataSource(
        source_name="github",
        display_name="GitHub",
        source_type="api",
        adapter_name="github_search",
        data_kind="trend_signal",
    )
    session.add(source)
    await session.flush()
    signal = TrendSignal(
        source_id=source.id,
        source_record_id="repo-1",
        source_url="https://github.com/example/repo",
        identity_hash="i" * 64,
    )
    session.add(signal)
    await session.flush()
    version = TrendSignalVersion(
        trend_signal_id=signal.id,
        version_number=1,
        schema_version="1.0",
        content_hash="c" * 64,
        signal_type="github_repository",
        title="example/repo",
        summary="A repository",
        keywords=["ai"],
        authors_or_org=["example"],
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        categories=["人工智能"],
        popularity=42,
        raw_payload_uri="local://signals/1",
        fetched_at=datetime.now(UTC),
    )
    session.add(version)
    upload = UploadBatch(
        source_id=source.id,
        filename="jobs.csv",
        raw_payload_uri="local://uploads/1",
        status="completed",
        total_count=3,
        accepted_count=2,
        rejected_count=1,
        errors=[{"row": 3, "error": "missing title"}],
    )
    session.add(upload)
    session.add_all(
        [
            OutboxEvent(
                event_type="jd.collected",
                aggregate_type="raw_job_version",
                aggregate_id="jd-1",
                stream_name="jd.collected.events",
                payload={"record_id": "jd-1"},
            ),
            OutboxEvent(
                event_type="trend_signal.collected",
                aggregate_type="trend_signal_version",
                aggregate_id="signal-1",
                stream_name="trend_signal.collected.events",
                payload={"record_id": "signal-1"},
            ),
        ]
    )
    await session.commit()

    redis = FakeRedis()
    assert await RedisStreamPublisher(redis).publish_pending(session) == 2
    assert [message[0] for message in redis.messages] == [
        "jd.collected.events",
        "trend_signal.collected.events",
    ]
    assert upload.id.startswith("upload_")
