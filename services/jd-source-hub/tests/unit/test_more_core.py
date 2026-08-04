import json
import logging

import pytest
from sqlalchemy import func, select

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult
from app.adapters.factory import build_adapter
from app.adapters.file_import import FileImportAdapter
from app.adapters.generic_job_posting import GenericJobPostingAdapter
from app.core.logging import JsonFormatter, sanitize
from app.domain.errors import ObjectStorageError
from app.fetchers.base import Fetcher
from app.models import DataSource, OutboxEvent, RawJobVersion
from app.services.collection import CollectionService
from app.storage.local import LocalObjectStorage
from app.storage.minio import MinIOObjectStorage
from app.workers.tasks import apply_discovery_policy


class StaticFetcher(Fetcher):
    async def fetch(self, request: FetchRequest) -> FetchResult:
        body = (
            b'<script type="application/ld+json">'
            b'{"@type":"JobPosting","identifier":{"value":"c1"},'
            b'"title":"Collector","description":"A complete offline collection description."}'
            b"</script>"
        )
        return FetchResult(target=request.url, status_code=200, content_type="text/html", body=body)


@pytest.mark.asyncio
async def test_collection_saves_raw_before_version(session, tmp_path):
    source = DataSource(
        source_name="collect", display_name="Collect", source_type="html", adapter_name="generic"
    )
    session.add(source)
    await session.flush()
    result = await CollectionService(
        LocalObjectStorage(tmp_path), {"http": StaticFetcher()}
    ).process_target(
        session,
        source.id,
        GenericJobPostingAdapter("collect"),
        DiscoveredTarget(target="https://example.test/c1"),
        "batch-1",
    )
    await session.commit()
    assert result.operation == "created"
    version = await session.scalar(select(RawJobVersion))
    assert (
        version
        and version.raw_payload_uri
        and await LocalObjectStorage(tmp_path).get_bytes(version.raw_payload_uri)
    )
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 2


@pytest.mark.parametrize(
    "name", ["greenhouse", "lever", "generic_job_posting", "boss_public", "file_import"]
)
def test_adapter_factory_branches(name):
    adapter = build_adapter("demo", name, "https://example.test", {})
    assert adapter is not None


def test_adapter_factory_configurable_and_unknown():
    config = {
        "list_page": {"url": "https://example.test/jobs", "job_link_selectors": ["a"]},
        "detail_page": {"title": ["h1"], "description": ["main"]},
    }
    assert build_adapter("demo", "configurable_html", None, config).source_name == "demo"
    with pytest.raises(ValueError):
        build_adapter("demo", "unknown", None, {})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,body,title",
    [
        (
            "job.json",
            b'{"id":"1","title":"JSON Role","description":"JSON description"}',
            "JSON Role",
        ),
        (
            "job.jsonl",
            b'{"id":"1","title":"JSONL Role","description":"JSONL description"}\n',
            "JSONL Role",
        ),
        ("job.csv", b"id,title,description\n1,CSV Role,CSV description\n", "CSV Role"),
        ("job.html", b"<title>HTML Role</title><main>HTML description</main>", "HTML Role"),
        ("job.txt", b"Plain text description", None),
    ],
)
async def test_file_import_formats(name, body, title):
    adapter = FileImportAdapter()
    raw = await adapter.transform(
        DiscoveredTarget(target=name), FetchResult(target=name, body=body), "b", "local://x"
    )
    assert raw.title_raw == title and raw.full_text


class Body:
    def read(self):
        return b"stored"


class S3Client:
    def __init__(self):
        self.put = None

    def put_object(self, **kwargs):
        self.put = kwargs

    def get_object(self, **kwargs):
        return {"Body": Body()}


@pytest.mark.asyncio
async def test_minio_storage_mock_and_uri_validation():
    client = S3Client()
    storage = MinIOObjectStorage(client, "bucket")
    uri = await storage.put_bytes("raw-data/x.json", b"stored", "application/json")
    assert uri == "s3://bucket/raw-data/x.json" and client.put["Metadata"]["sha256"]
    assert await storage.get_bytes(uri) == b"stored"
    with pytest.raises(ObjectStorageError):
        await storage.get_bytes("s3://other/../secret")


def test_structured_logging_redacts_credentials():
    assert sanitize(
        {"Authorization": "secret", "nested": {"cookie": "x", "api_key": "key"}}
    ) == {
        "Authorization": "[REDACTED]",
        "nested": {"cookie": "[REDACTED]", "api_key": "[REDACTED]"},
    }
    record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
    record.context = {"token": "secret", "source_name": "demo"}
    parsed = json.loads(JsonFormatter().format(record))
    assert parsed["token"] == "[REDACTED]" and parsed["source_name"] == "demo"


def test_structured_logging_redacts_credentials_embedded_in_urls():
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        'GET https://api.example.test/works?api_key=secret-key&limit=10 "200 OK"',
        (),
        None,
    )

    parsed = json.loads(JsonFormatter().format(record))

    assert "secret-key" not in parsed["message"]
    assert "api_key=[REDACTED]" in parsed["message"]


def test_discovery_policy_filters_titles_and_enforces_target_limit():
    targets = [
        DiscoveredTarget(target="https://example.test/1", metadata={"listing_title": "AI"}),
        DiscoveredTarget(
            target="https://example.test/2",
            metadata={"summary": {"text": "Robotics Engineer"}},
        ),
        DiscoveredTarget(
            target="https://example.test/3",
            metadata={"summary": {"title": "Finance Manager"}},
        ),
        DiscoveredTarget(
            target="https://example.test/4",
            metadata={"summary": {"title": "Retail Sales"}},
        ),
    ]
    selected = apply_discovery_policy(
        targets,
        {
            "discovery_include_terms": ["ai", "robot"],
            "discovery_exclude_terms": ["manager"],
            "max_targets_per_run": 1,
        },
    )
    assert [target.target for target in selected] == ["https://example.test/1"]
    ai_only = apply_discovery_policy(
        targets,
        {"discovery_include_terms": ["ai"], "max_targets_per_run": 10},
    )
    assert [target.target for target in ai_only] == ["https://example.test/1"]
    assert apply_discovery_policy(targets, {"discovery_include_terms": "ai"}) == targets
