import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.adapters.ashby import AshbyAdapter
from app.adapters.base import FetchResult
from app.adapters.lever import LeverAdapter
from app.domain.errors import NetworkFetchError
from app.models import CrawlBatch, CrawlTask, DataSource
from app.services.checkpoints import SourceCheckpointService
from app.services.discovery import DiscoveryCoordinator
from app.storage.local import LocalObjectStorage


class LeverPageFetcher:
    def __init__(self, *, fail_once_at: int | None = None) -> None:
        self.fail_once_at = fail_once_at
        self.failed = False
        self.offsets: list[int] = []
        self.pages = {
            0: [
                {"id": "1", "text": "AI Agent Engineer", "hostedUrl": "https://jobs/1"},
                {"id": "2", "text": "RAG Engineer", "hostedUrl": "https://jobs/2"},
            ],
            2: [{"id": "3", "text": "Java AI Engineer", "hostedUrl": "https://jobs/3"}],
        }

    async def fetch(self, request):
        offset = int(request.params["skip"])
        self.offsets.append(offset)
        if offset == self.fail_once_at and not self.failed:
            self.failed = True
            raise NetworkFetchError("temporary failure")
        return FetchResult(
            target=request.url,
            status_code=200,
            content_type="application/json",
            body=json.dumps(self.pages.get(offset, [])).encode(),
        )


class AshbyBoardFetcher:
    def __init__(self) -> None:
        self.calls = 0

    async def fetch(self, request):
        self.calls += 1
        body = {
            "jobs": [
                {
                    "id": "a1",
                    "title": "AI Agent Engineer",
                    "jobUrl": "https://jobs/a1",
                    "descriptionPlain": "Build agentic AI systems",
                },
                {
                    "id": "a2",
                    "title": "RAG Engineer",
                    "jobUrl": "https://jobs/a2",
                    "descriptionPlain": "Build vector retrieval",
                },
            ]
        }
        return FetchResult(
            target=request.url,
            status_code=200,
            content_type="application/json",
            body=json.dumps(body).encode(),
        )


async def _source_and_batch(session, *, adapter_name: str, config: dict, url: str):
    source = DataSource(
        source_name=f"test_{adapter_name}",
        display_name="Test",
        source_type="api",
        adapter_name=adapter_name,
        base_url=url,
        enabled=True,
        config=config,
    )
    session.add(source)
    await session.flush()
    batch = CrawlBatch(source_id=source.id, status="running")
    session.add(batch)
    await session.commit()
    return source, batch


@pytest.mark.asyncio
async def test_lever_failure_persists_page_and_retry_resumes_from_checkpoint(
    session, tmp_path: Path
) -> None:
    url = "https://api.lever.co/v0/postings/test"
    source, batch = await _source_and_batch(
        session,
        adapter_name="lever",
        url=url,
        config={"api_url": url, "team": "Test", "page_size": 2, "max_targets_per_run": 50},
    )
    adapter = LeverAdapter(source.source_name, url, "Test")
    failing_fetcher = LeverPageFetcher(fail_once_at=2)
    coordinator = DiscoveryCoordinator(LocalObjectStorage(tmp_path / "raw"))

    with pytest.raises(NetworkFetchError):
        await coordinator.discover_and_persist(
            session, source, batch, adapter, failing_fetcher, max_retries=3
        )

    assert await session.scalar(select(func.count()).select_from(CrawlTask)) == 2
    checkpoint = await SourceCheckpointService().get(session, source.id, "listing_pagination")
    assert checkpoint is not None
    assert checkpoint.cursor_data["offset"] == 2
    assert checkpoint.cursor_data["batch_id"] == batch.id

    retry_fetcher = LeverPageFetcher()
    result = await coordinator.discover_and_persist(
        session, source, batch, adapter, retry_fetcher, max_retries=3
    )

    assert retry_fetcher.offsets == [2]
    assert result.discovered_count == 3
    assert result.complete is True
    assert await session.scalar(select(func.count()).select_from(CrawlTask)) == 3
    await session.refresh(batch)
    assert batch.discovery_complete is True


@pytest.mark.asyncio
async def test_ashby_listing_is_fetched_once_and_embedded_in_all_tasks(
    session, tmp_path: Path
) -> None:
    url = "https://api.ashbyhq.com/posting-api/job-board/test"
    source, batch = await _source_and_batch(
        session,
        adapter_name="ashby",
        url=url,
        config={"api_url": url, "company": "Test", "max_targets_per_run": 50},
    )
    fetcher = AshbyBoardFetcher()
    coordinator = DiscoveryCoordinator(LocalObjectStorage(tmp_path / "raw"))

    result = await coordinator.discover_and_persist(
        session, source, batch, AshbyAdapter(source.source_name, url, "Test"), fetcher
    )

    assert fetcher.calls == 1
    assert result.discovered_count == 2
    tasks = list((await session.scalars(select(CrawlTask).order_by(CrawlTask.target))).all())
    assert [task.task_metadata["embedded_record"]["id"] for task in tasks] == ["a1", "a2"]
    assert len({task.task_metadata["listing_raw_payload_uri"] for task in tasks}) == 1
