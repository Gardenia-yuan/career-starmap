from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import TaskDispatcher, get_object_storage, get_task_dispatcher
from app.core.database import get_session
from app.main import app
from app.models import Base
from app.storage.local import LocalObjectStorage


class TestDispatcher(TaskDispatcher):
    def discover_batch(self, batch_id: str) -> str:
        return f"test-discover-{batch_id}"

    def retry_target(self, task_id: str) -> str:
        return f"test-retry-{task_id}"


@pytest.fixture
async def client(tmp_path) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'api.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_object_storage] = lambda: LocalObjectStorage(tmp_path / "raw")
    app.dependency_overrides[get_task_dispatcher] = lambda: TestDispatcher()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as value:
        yield value
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_source_crud_disable_and_queued_run(client):
    body = {
        "source_name": "api_demo",
        "display_name": "API Demo",
        "source_type": "html",
        "adapter_name": "generic_job_posting",
        "base_url": "https://example.test/jobs",
    }
    created = await client.post("/api/v1/sources", json=body)
    assert created.status_code == 201
    source_id = created.json()["id"]
    assert (await client.post(f"/api/v1/sources/{source_id}/run")).status_code == 409
    assert (await client.post(f"/api/v1/sources/{source_id}/enable")).json()["enabled"] is True
    queued = await client.post(f"/api/v1/sources/{source_id}/run")
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    listing = await client.get("/api/v1/sources?limit=10")
    assert listing.json()["total"] == 1


@pytest.mark.asyncio
async def test_agents_stub_live_and_openapi(client):
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    assert (await client.get("/openapi.json")).status_code == 200
    payload = {
        "task_id": "stub-task",
        "agent_name": "CleaningTrustAgent",
        "action": "clean",
        "created_at": "2026-07-24T00:00:00Z",
    }
    result = await client.post("/api/v1/agents/execute", json=payload)
    assert result.status_code == 200 and result.json()["status"] == "not_implemented"
    assert (await client.get("/api/v1/agent-runs")).json()["total"] == 1


@pytest.mark.asyncio
async def test_unified_validation_error(client):
    response = await client.post("/api/v1/sources", json={"source_name": "bad name"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
