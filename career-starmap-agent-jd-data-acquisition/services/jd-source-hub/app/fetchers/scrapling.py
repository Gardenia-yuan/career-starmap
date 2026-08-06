"""Policy-safe Scrapling fetcher for public, server-rendered pages.

Scrapling is used as the HTTP/parsing transport only. This wrapper deliberately
disables browser impersonation and stealth headers, identifies this collector,
obeys robots.txt, and keeps the same resource bounds as the other fetchers.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from app.adapters.base import FetchRequest, FetchResult
from app.domain.errors import (
    AccessDeniedError,
    AuthenticationRequiredError,
    CaptchaDetectedError,
    NetworkFetchError,
    PayloadTooLargeError,
    RateLimitedError,
)
from app.fetchers.base import Fetcher

ScraplingRequest = Callable[..., Awaitable[Any]]


class ScraplingFetcher(Fetcher):
    """Fetch public HTML with Scrapling without evasion or access bypasses."""

    def __init__(
        self,
        timeout: float = 30,
        max_response_bytes: int = 10_485_760,
        max_concurrency: int = 2,
        rate_limit_per_minute: int = 20,
        max_retries: int = 3,
        max_retry_delay: float = 30,
        user_agent: str = "CareerStarMap/1.0 (+public-research-collector)",
        request_impl: ScraplingRequest | None = None,
    ) -> None:
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes
        self.max_retries = max_retries
        self.max_retry_delay = max_retry_delay
        self.user_agent = user_agent
        self._request_impl = request_impl
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._interval = 60 / max(rate_limit_per_minute, 1)
        self._last_request: dict[str, float] = defaultdict(float)
        self._rate_lock = asyncio.Lock()
        self._robots_cache: dict[str, RobotFileParser] = {}
        self._robots_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def _throttle(self, host: str) -> None:
        async with self._rate_lock:
            wait = self._interval - (time.monotonic() - self._last_request[host])
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request[host] = time.monotonic()

    def _get_request_impl(self) -> ScraplingRequest:
        if self._request_impl is not None:
            return self._request_impl
        try:
            from scrapling.fetchers import AsyncFetcher
        except ImportError as exc:  # pragma: no cover - optional runtime dependency
            raise NetworkFetchError(
                "Scrapling fetcher is not installed; run `uv sync --extra scrapling`"
            ) from exc
        return AsyncFetcher.get

    @staticmethod
    def _origin_and_host(url: str) -> tuple[str, str]:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise AccessDeniedError("Scrapling only accepts HTTP(S) URLs with a hostname")
        if parsed.username or parsed.password:
            raise AccessDeniedError("embedded URL credentials are not allowed")
        origin = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
        return origin, parsed.hostname

    async def _raw_get(self, url: str, headers: dict[str, str], params: dict[str, Any]) -> Any:
        _, host = self._origin_and_host(url)
        await self._throttle(host)
        try:
            return await self._get_request_impl()(
                url,
                params=params,
                headers=headers,
                timeout=self.timeout,
                follow_redirects="safe",
                stealthy_headers=False,
                impersonate=None,
            )
        except (AccessDeniedError, AuthenticationRequiredError, CaptchaDetectedError):
            raise
        except Exception as exc:
            raise NetworkFetchError(str(exc)) from exc

    @staticmethod
    def _status(response: Any) -> int:
        return int(getattr(response, "status", getattr(response, "status_code", 0)) or 0)

    @staticmethod
    def _headers(response: Any) -> dict[str, str]:
        raw = getattr(response, "headers", {}) or {}
        if isinstance(raw, Mapping):
            return {str(key).lower(): str(value) for key, value in raw.items()}
        return {}

    @staticmethod
    def _body(response: Any) -> bytes:
        body = getattr(response, "body", None)
        if body is None:
            body = getattr(response, "content", b"")
        if body is None:
            return b""
        if isinstance(body, str):
            return body.encode()
        return bytes(body)

    async def _robots_parser(self, url: str, headers: dict[str, str]) -> RobotFileParser:
        origin, _ = self._origin_and_host(url)
        cached = self._robots_cache.get(origin)
        if cached is not None:
            return cached
        async with self._robots_locks[origin]:
            cached = self._robots_cache.get(origin)
            if cached is not None:
                return cached
            robots_url = f"{origin}/robots.txt"
            response = await self._raw_get(robots_url, headers, {})
            status = self._status(response)
            parser = RobotFileParser(robots_url)
            if status in {404, 410}:
                parser.parse([])
            elif 200 <= status < 300:
                parser.parse(self._body(response).decode("utf-8", errors="replace").splitlines())
            else:
                raise AccessDeniedError(f"cannot verify robots.txt (HTTP {status})")
            self._robots_cache[origin] = parser
            return parser

    @staticmethod
    def _raise_for_status(status: int, headers: Mapping[str, str]) -> None:
        if status == 429:
            raw_retry = headers.get("retry-after")
            try:
                retry_after = float(raw_retry) if raw_retry else None
            except ValueError:
                retry_after = None
            raise RateLimitedError("source returned HTTP 429", retry_after)
        if status == 401:
            raise AuthenticationRequiredError("source requires authentication")
        if status == 403:
            raise AccessDeniedError("source denied access")
        if status >= 500 or status == 0:
            raise NetworkFetchError(f"source returned HTTP {status}")

    async def fetch(self, request: FetchRequest) -> FetchResult:
        if request.method.upper() != "GET":
            raise AccessDeniedError("Scrapling fetcher only permits GET requests")
        headers = {"User-Agent": self.user_agent, **request.headers}
        parser = await self._robots_parser(request.url, headers)
        if not parser.can_fetch(self.user_agent, request.url):
            raise AccessDeniedError("robots.txt does not permit this URL")

        for attempt in range(self.max_retries + 1):
            try:
                async with self._semaphore:
                    response = await self._raw_get(request.url, headers, request.params)
                response_headers = self._headers(response)
                status = self._status(response)
                self._raise_for_status(status, response_headers)
                body = self._body(response)
                if len(body) > self.max_response_bytes:
                    raise PayloadTooLargeError("response exceeds configured maximum")
                preview = body[:200_000].decode("utf-8", errors="ignore").lower()
                if "captcha" in preview or "验证码" in preview:
                    raise CaptchaDetectedError("source presented a CAPTCHA")
                if "login required" in preview or "请登录" in preview:
                    raise AuthenticationRequiredError("source requires login")
                safe_headers = {
                    key: value
                    for key, value in response_headers.items()
                    if key
                    in {
                        "etag",
                        "last-modified",
                        "content-type",
                        "content-length",
                        "retry-after",
                        "cache-control",
                    }
                }
                final_url = str(getattr(response, "url", request.url) or request.url)
                return FetchResult(
                    target=request.url,
                    status_code=status,
                    content_type=response_headers.get("content-type"),
                    body=body,
                    final_url=final_url,
                    headers=safe_headers,
                    metadata={**request.metadata, "fetch_engine": "scrapling"},
                )
            except (NetworkFetchError, RateLimitedError) as exc:
                if attempt >= self.max_retries:
                    raise
                requested = exc.retry_after if isinstance(exc, RateLimitedError) else None
                delay = requested if requested is not None else 0.25 * (2**attempt)
                await asyncio.sleep(min(delay, self.max_retry_delay))
        raise AssertionError("retry loop must return or raise")
