import asyncio
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult
from app.adapters.generic_job_posting import GenericJobPostingAdapter
from app.fetchers.base import Fetcher
from app.models import Base, DataSource, RawJobVersion
from app.services.collection import CollectionService
from app.services.outbox import RedisStreamPublisher
from app.storage.local import LocalObjectStorage


class FixtureFetcher(Fetcher):
    def __init__(self, html: str):
        self.html = html

    async def fetch(self, request: FetchRequest) -> FetchResult:
        return FetchResult(
            target=request.url,
            status_code=200,
            content_type="text/html",
            body=self.html.encode(),
            final_url=request.url,
        )


class DemoStream:
    def __init__(self):
        self.messages = []

    async def xadd(self, stream, fields):
        self.messages.append({"stream": stream, **fields})
        return f"{len(self.messages)}-0"


def html(description: str) -> str:
    payload = {
        "@type": "JobPosting",
        "identifier": {"value": "demo-1"},
        "title": "Python Engineer",
        "hiringOrganization": {"name": "Fixture Co"},
        "description": description,
    }
    return f'<script type="application/ld+json">{json.dumps(payload)}</script>'


async def main() -> None:
    # Demo 必须完全离线且结果可重复，因此不读取 .env 中的生产 DATABASE_URL。
    demo_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    demo_sessions = async_sessionmaker(demo_engine, expire_on_commit=False)
    try:
        async with demo_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with demo_sessions() as session:
            source = DataSource(
                source_name="offline_demo",
                display_name="Offline Demo",
                source_type="html",
                adapter_name="generic_job_posting",
                enabled=True,
            )
            session.add(source)
            await session.flush()
            adapter = GenericJobPostingAdapter("offline_demo")
            target = DiscoveredTarget(
                target="https://fixture.test/jobs/demo-1", source_job_id="demo-1"
            )
            operations = []
            for body in (
                html("Original public job description."),
                html("Original public job description."),
                html("Updated public job description."),
            ):
                service = CollectionService(
                    LocalObjectStorage(Path("data/demo")), {"http": FixtureFetcher(body)}
                )
                operations.append(
                    (
                        await service.process_target(
                            session, source.id, adapter, target, "demo-batch"
                        )
                    ).operation
                )
                await session.commit()
            versions = list(
                (
                    await session.scalars(
                        select(RawJobVersion).order_by(RawJobVersion.version_number)
                    )
                ).all()
            )
            stream = DemoStream()
            publisher = RedisStreamPublisher(stream)
            published = await publisher.publish_pending(session)
            await session.commit()
            print(
                json.dumps(
                    {
                        "operations": operations,
                        "version_history": [
                            {"id": row.id, "number": row.version_number, "text": row.full_text}
                            for row in versions
                        ],
                        "outbox_published": published,
                        "redis_stream_messages": stream.messages,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    finally:
        await demo_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
