from types import SimpleNamespace

import pytest

from app.adapters.base import FetchRequest
from app.domain.errors import AccessDeniedError, CaptchaDetectedError
from app.fetchers.scrapling import ScraplingFetcher


def response(url: str, body: bytes, status: int = 200) -> SimpleNamespace:
    return SimpleNamespace(
        url=url,
        body=body,
        status=status,
        headers={"content-type": "text/html; charset=utf-8"},
    )


@pytest.mark.asyncio
async def test_scrapling_fetcher_obeys_robots_and_disables_stealth() -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    async def fake_get(url: str, **kwargs: object) -> SimpleNamespace:
        calls.append((url, kwargs))
        if url.endswith("/robots.txt"):
            return response(url, b"User-agent: *\nAllow: /jobs\nDisallow: /private")
        return response(url, b"<main>AI engineer</main>")

    fetcher = ScraplingFetcher(
        request_impl=fake_get,
        rate_limit_per_minute=1_000_000,
        max_retries=0,
    )
    result = await fetcher.fetch(
        FetchRequest(url="https://example.test/jobs/42", fetcher_type="scrapling")
    )

    assert result.body == b"<main>AI engineer</main>"
    assert result.metadata["fetch_engine"] == "scrapling"
    assert [call[0] for call in calls] == [
        "https://example.test/robots.txt",
        "https://example.test/jobs/42",
    ]
    for _, kwargs in calls:
        assert kwargs["stealthy_headers"] is False
        assert kwargs["impersonate"] is None
        assert kwargs["follow_redirects"] == "safe"
        assert str(kwargs["headers"]["User-Agent"]).startswith("CareerStarMap/")


@pytest.mark.asyncio
async def test_scrapling_fetcher_blocks_robots_disallow() -> None:
    async def fake_get(url: str, **kwargs: object) -> SimpleNamespace:
        del kwargs
        return response(url, b"User-agent: *\nDisallow: /private")

    fetcher = ScraplingFetcher(request_impl=fake_get, rate_limit_per_minute=1_000_000)
    with pytest.raises(AccessDeniedError, match="robots.txt"):
        await fetcher.fetch(
            FetchRequest(url="https://example.test/private/42", fetcher_type="scrapling")
        )


@pytest.mark.asyncio
async def test_scrapling_fetcher_stops_on_captcha() -> None:
    async def fake_get(url: str, **kwargs: object) -> SimpleNamespace:
        del kwargs
        if url.endswith("/robots.txt"):
            return response(url, b"User-agent: *\nAllow: /")
        return response(url, "请完成验证码".encode())

    fetcher = ScraplingFetcher(request_impl=fake_get, rate_limit_per_minute=1_000_000)
    with pytest.raises(CaptchaDetectedError):
        await fetcher.fetch(
            FetchRequest(url="https://example.test/jobs/42", fetcher_type="scrapling")
        )
