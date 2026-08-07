import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol


class RateLimiter(Protocol):
    async def acquire(self, source_id: str, host: str, per_minute: int) -> None: ...


LUA_NEXT_SLOT = """
local current_time = redis.call('TIME')
local now_ms = current_time[1] * 1000 + math.floor(current_time[2] / 1000)
local next_ms = tonumber(redis.call('GET', KEYS[1]) or '0')
if next_ms > now_ms then
  return next_ms - now_ms
end
local interval_ms = tonumber(ARGV[1])
redis.call('SET', KEYS[1], now_ms + interval_ms, 'PX', math.max(interval_ms * 2, 1000))
return 0
"""


class DistributedRateLimiter:
    def __init__(
        self,
        redis: Any,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.redis = redis
        self.sleep = sleep

    async def acquire(self, source_id: str, host: str, per_minute: int) -> None:
        interval_ms = max(1, round(60_000 / max(per_minute, 1)))
        key = f"jd-source-hub:rate:{source_id}:{host.casefold()}"
        while True:
            wait_ms = int(await self.redis.eval(LUA_NEXT_SLOT, 1, key, interval_ms))
            if wait_ms <= 0:
                return
            await self.sleep(wait_ms / 1000)
