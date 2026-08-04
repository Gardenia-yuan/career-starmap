import asyncio
from types import SimpleNamespace

from app.core.config import Settings
from app.workers.tasks import build_http_fetcher, run_async


async def current_loop() -> asyncio.AbstractEventLoop:
    return asyncio.get_running_loop()


def test_run_async_reuses_one_event_loop_per_worker_process() -> None:
    first = run_async(current_loop())
    second = run_async(current_loop())

    assert first is second
    assert not second.is_closed()


def test_worker_http_fetcher_uses_configured_response_limit() -> None:
    settings = Settings(
        default_request_timeout=12,
        default_max_response_bytes=20_971_520,
        default_max_retries=1,
    )
    source = SimpleNamespace(rate_limit_per_minute=7, max_concurrency=3)

    fetcher = build_http_fetcher(source, settings)

    assert fetcher.timeout == 12
    assert fetcher.max_response_bytes == 20_971_520
    assert fetcher.max_retries == 1
