import asyncio
import time
from collections import defaultdict
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from app.adapters.base import FetchRequest, FetchResult
from app.core.logging import suppress_sensitive_url_loggers
from app.domain.errors import (
    AccessDeniedError,
    AuthenticationRequiredError,
    NetworkFetchError,
    PayloadTooLargeError,
    RateLimitedError,
)
from app.fetchers.base import Fetcher
from app.services.distributed_limiter import RateLimiter

suppress_sensitive_url_loggers()


class HTTPFetcher(Fetcher):
    def __init__(
        self,
        timeout: float = 30,
        max_response_bytes: int = 10_485_760,
        max_concurrency: int = 2,
        rate_limit_per_minute: int = 20,
        max_retries: int = 3,
        max_retry_delay: float = 30,
        user_agent: str = "JobConstellation/0.1 (+public-jobs-collector)",
        client: httpx.AsyncClient | None = None,
        limiter: RateLimiter | None = None,
        source_id: str = "",
    ) -> None:
        self.timeout, self.max_response_bytes = timeout, max_response_bytes
        self.user_agent, self.client = user_agent, client
        self.max_retries, self.max_retry_delay = max_retries, max_retry_delay
        self.limiter, self.source_id = limiter, source_id
        self.rate_limit_per_minute = rate_limit_per_minute
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._interval = 60 / max(rate_limit_per_minute, 1)
        self._last_request: dict[str, float] = defaultdict(float)
        self._rate_lock = asyncio.Lock()

    async def _throttle(self, host: str) -> None:
        if self.limiter is not None and self.source_id:
            await self.limiter.acquire(self.source_id, host, self.rate_limit_per_minute)
            return
        async with self._rate_lock:
            wait = self._interval - (time.monotonic() - self._last_request[host])
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request[host] = time.monotonic()

    async def fetch(self, request: FetchRequest) -> FetchResult:
        for attempt in range(self.max_retries + 1):
            try:
                return await self._fetch_once(request)
            except (NetworkFetchError, RateLimitedError) as exc:
                if attempt >= self.max_retries:
                    raise
                requested_delay = exc.retry_after if isinstance(exc, RateLimitedError) else None
                delay = requested_delay if requested_delay is not None else 0.25 * (2**attempt)
                await asyncio.sleep(min(delay, self.max_retry_delay))
        raise AssertionError("retry loop must return or raise")

    async def _fetch_once(self, request: FetchRequest) -> FetchResult:
        headers = {"User-Agent": self.user_agent, **request.headers}
        safe_response_headers = {
            "etag",
            "last-modified",
            "content-type",
            "content-length",
            "retry-after",
            "cache-control",
        }
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        try:
            async with self._semaphore:
                await self._throttle(httpx.URL(request.url).host or "")
                try:
                    response = await client.request(
                        request.method, request.url, headers=headers, params=request.params
                    )
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    raise NetworkFetchError(str(exc)) from exc
                if response.status_code == 429:
                    raw_retry = response.headers.get("retry-after")
                    retry_after = self._retry_after_seconds(raw_retry)
                    raise RateLimitedError("source returned HTTP 429", retry_after)
                if response.status_code == 401:
                    raise AuthenticationRequiredError("source requires authentication")
                if response.status_code == 403:
                    raise AccessDeniedError("source denied access")
                if response.status_code >= 500:
                    raise NetworkFetchError(f"source returned HTTP {response.status_code}")
                body = response.content
                if len(body) > self.max_response_bytes:
                    raise PayloadTooLargeError("response exceeds configured maximum")
                return FetchResult(
                    target=request.url,
                    status_code=response.status_code,
                    content_type=response.headers.get("content-type"),
                    body=body,
                    final_url=str(response.url),
                    headers={
                        key.lower(): value
                        for key, value in response.headers.items()
                        if key.lower() in safe_response_headers
                    },
                    metadata=request.metadata,
                )
        finally:
            if owns_client:
                await client.aclose()

    @staticmethod
    def _retry_after_seconds(value: str | None) -> float | None:
        if not value:
            return None
        if value.isdigit():
            return float(value)
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
