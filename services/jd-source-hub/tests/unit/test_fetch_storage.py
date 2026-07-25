import httpx
import pytest
import respx

from app.adapters.base import FetchRequest
from app.domain.errors import (
    AccessDeniedError,
    ObjectStorageError,
    PayloadTooLargeError,
    RateLimitedError,
)
from app.fetchers.file import AccessError, FileFetcher
from app.fetchers.http import HTTPFetcher
from app.storage.local import LocalObjectStorage


@pytest.mark.asyncio
async def test_local_storage_roundtrip_metadata_and_traversal(tmp_path):
    storage = LocalObjectStorage(tmp_path)
    uri = await storage.put_bytes("raw-data/demo/x.html", b"hello", "text/html")
    assert uri == "local://raw-data/demo/x.html"
    assert await storage.get_bytes(uri) == b"hello"
    assert (tmp_path / "raw-data/demo/x.html.metadata.json").exists()
    with pytest.raises(ObjectStorageError):
        await storage.get_bytes("local://../secret")


@pytest.mark.asyncio
async def test_file_fetcher_root_size_and_type(tmp_path):
    path = tmp_path / "jobs.json"
    path.write_text("{}")
    fetched = await FileFetcher(tmp_path, max_bytes=10).fetch(
        FetchRequest(url=path.as_uri(), fetcher_type="file")
    )
    assert fetched.body == b"{}"
    outside = tmp_path.parent / "outside.json"
    outside.write_text("{}")
    with pytest.raises(AccessError):
        await FileFetcher(tmp_path).fetch(FetchRequest(url=outside.as_uri(), fetcher_type="file"))
    big = tmp_path / "big.txt"
    big.write_text("x" * 20)
    with pytest.raises(PayloadTooLargeError):
        await FileFetcher(tmp_path, max_bytes=10).fetch(
            FetchRequest(url=big.as_uri(), fetcher_type="file")
        )


@pytest.mark.asyncio
@respx.mock
async def test_http_headers_etag_304_and_limits():
    route = respx.get("https://example.test/job").mock(
        return_value=httpx.Response(304, headers={"ETag": "abc"})
    )
    fetcher = HTTPFetcher(rate_limit_per_minute=100000, max_response_bytes=4)
    result = await fetcher.fetch(
        FetchRequest(
            url="https://example.test/job", fetcher_type="http", headers={"If-None-Match": "abc"}
        )
    )
    assert result.status_code == 304 and result.headers["etag"] == "abc"
    assert route.calls[0].request.headers["if-none-match"] == "abc"
    respx.get("https://example.test/big").mock(return_value=httpx.Response(200, content=b"12345"))
    with pytest.raises(PayloadTooLargeError):
        await fetcher.fetch(FetchRequest(url="https://example.test/big", fetcher_type="http"))


@pytest.mark.asyncio
@respx.mock
async def test_http_error_classification():
    fetcher = HTTPFetcher(rate_limit_per_minute=100000, max_retries=0)
    respx.get("https://example.test/rate").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "2"})
    )
    with pytest.raises(RateLimitedError) as caught:
        await fetcher.fetch(FetchRequest(url="https://example.test/rate", fetcher_type="http"))
    assert caught.value.retry_after == 2
    respx.get("https://example.test/deny").mock(return_value=httpx.Response(403))
    with pytest.raises(AccessDeniedError):
        await fetcher.fetch(FetchRequest(url="https://example.test/deny", fetcher_type="http"))


@pytest.mark.asyncio
@respx.mock
async def test_http_5xx_has_finite_retry():
    route = respx.get("https://example.test/flaky").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, text="ok")]
    )
    fetcher = HTTPFetcher(rate_limit_per_minute=100000, max_retries=1, max_retry_delay=0)
    result = await fetcher.fetch(
        FetchRequest(url="https://example.test/flaky", fetcher_type="http")
    )
    assert result.body == b"ok" and route.call_count == 2
