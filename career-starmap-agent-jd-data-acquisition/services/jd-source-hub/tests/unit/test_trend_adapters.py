import json

import httpx
import pytest
import respx

from app.adapters.base import DiscoveredTarget, FetchResult
from app.adapters.factory import build_trend_adapter
from app.adapters.github_search import GitHubSearchAdapter
from app.adapters.papers import ArxivAdapter, OpenAlexAdapter
from app.core.config import get_settings
from app.domain.errors import AuthenticationRequiredError
from app.fetchers.http import HTTPFetcher


def result(body: str, content_type: str) -> FetchResult:
    return FetchResult(
        target="https://api.example.test/item",
        status_code=200,
        content_type=content_type,
        body=body.encode(),
    )


@pytest.mark.asyncio
async def test_github_repository_signal_mapping_without_token_leakage():
    adapter = GitHubSearchAdapter("github", token="secret-token")
    listing = {
        "items": [
            {
                "id": 42,
                "url": "https://api.github.com/repositories/42",
                "html_url": "https://github.com/example/ai-platform",
                "full_name": "example/ai-platform",
            }
        ]
    }
    targets = await adapter.discover(listing)
    request = adapter.build_fetch_request(targets[0])
    repo = {
        **listing["items"][0],
        "description": "Machine learning data platform",
        "topics": ["machine-learning", "big-data"],
        "owner": {"login": "example"},
        "created_at": "2025-01-01T00:00:00Z",
        "pushed_at": "2026-08-01T00:00:00Z",
        "stargazers_count": 123,
    }
    signal = await adapter.transform(
        targets[0],
        result(json.dumps(repo), "application/json"),
        "batch",
        "local://github/42",
    )

    assert request.headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in str(request.metadata)
    assert signal.signal_type == "github_repository"
    assert signal.title == "example/ai-platform"
    assert signal.categories == ["人工智能", "大数据"]
    assert signal.popularity == 123
    assert signal.source_record_id == "42"


@pytest.mark.asyncio
async def test_arxiv_atom_signal_mapping():
    adapter = ArxivAdapter("arxiv")
    atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2608.00001v1</id>
        <updated>2026-08-02T00:00:00Z</updated>
        <published>2026-08-01T00:00:00Z</published>
        <title>Machine Learning for IoT Systems</title>
        <summary>A study of intelligent connected devices.</summary>
        <author><name>Alice Example</name></author>
        <category term="cs.AI" />
      </entry>
    </feed>"""
    targets = await adapter.discover({"xml": atom})
    signal = await adapter.transform(
        targets[0], result(atom, "application/atom+xml"), "batch", "local://arxiv/1"
    )

    assert "id_list=2608.00001v1" in adapter.build_fetch_request(targets[0]).url
    assert signal.signal_type == "paper"
    assert signal.authors_or_org == ["Alice Example"]
    assert signal.categories == ["人工智能", "智能系统", "物联网"]
    assert signal.source_record_id == "2608.00001v1"


def test_openalex_configured_api_key_authenticates_discovery_and_detail_requests(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "test-openalex-api-key")
    monkeypatch.setenv("OPENALEX_MAILTO", "legacy@example.test")
    get_settings.cache_clear()
    try:
        adapter = build_trend_adapter("openalex", "openalex", None, {})
        discovered_target = adapter.build_discovery_request("https://api.openalex.org/works")
        detail_target = adapter.build_fetch_request(
            DiscoveredTarget(target="https://openalex.org/W123", source_job_id="W123")
        )

        assert discovered_target.params == {"api_key": "test-openalex-api-key"}
        assert detail_target.params == {"api_key": "test-openalex-api-key"}
        assert "mailto" not in discovered_target.params
        assert "mailto" not in detail_target.params
        assert "test-openalex-api-key" not in repr(get_settings())
    finally:
        get_settings.cache_clear()


def test_openalex_missing_api_key_fails_before_network_access():
    adapter = OpenAlexAdapter("openalex")

    with pytest.raises(AuthenticationRequiredError, match="OPENALEX_API_KEY"):
        adapter.build_discovery_request("https://api.openalex.org/works")


@pytest.mark.asyncio
@respx.mock
async def test_openalex_rejected_api_key_is_not_retried():
    adapter = OpenAlexAdapter("openalex", api_key="test-rejected-openalex-key")
    target = (await adapter.discover({"results": [{"id": "https://openalex.org/W123"}]}))[0]
    request = adapter.build_fetch_request(target)
    route = respx.get(
        "https://api.openalex.org/works/W123",
        params={"api_key": "test-rejected-openalex-key"},
    ).mock(return_value=httpx.Response(401, json={"error": "invalid api key"}))

    with pytest.raises(AuthenticationRequiredError):
        await HTTPFetcher(rate_limit_per_minute=100000, max_retries=3).fetch(request)

    assert route.call_count == 1


@pytest.mark.asyncio
async def test_openalex_signal_mapping_and_hash_changes():
    adapter = OpenAlexAdapter("openalex", api_key="test-openalex-api-key")
    listing = {
        "results": [
            {
                "id": "https://openalex.org/W123",
                "doi": "https://doi.org/10.1/example",
                "display_name": "Big Data Systems",
            }
        ]
    }
    targets = await adapter.discover(listing)
    work = {
        **listing["results"][0],
        "abstract_inverted_index": {"A": [0], "Spark": [1], "study": [2]},
        "authorships": [{"author": {"display_name": "Bob Example"}}],
        "publication_date": "2026-01-02",
        "updated_date": "2026-08-01T00:00:00Z",
        "topics": [{"display_name": "Big Data"}],
        "cited_by_count": 10,
    }
    left = await adapter.transform(
        targets[0],
        result(json.dumps(work), "application/json"),
        "batch",
        "local://openalex/1",
    )
    work["cited_by_count"] = 11
    right = await adapter.transform(
        targets[0],
        result(json.dumps(work), "application/json"),
        "batch",
        "local://openalex/2",
    )

    request = adapter.build_fetch_request(targets[0])
    assert request.params["api_key"] == "test-openalex-api-key"
    assert left.summary == "A Spark study"
    assert left.authors_or_org == ["Bob Example"]
    assert left.categories == ["大数据"]
    assert left.content_hash != right.content_hash
