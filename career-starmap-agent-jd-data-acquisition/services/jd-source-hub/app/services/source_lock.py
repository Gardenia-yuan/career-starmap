import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from app.domain.errors import SourceAlreadyRunningError


class InMemorySourceLock:
    def __init__(self) -> None:
        self._active: set[str] = set()
        self._guard = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self, source_id: str, acquire_timeout: float = 0) -> AsyncIterator[None]:
        del acquire_timeout
        async with self._guard:
            if source_id in self._active:
                raise SourceAlreadyRunningError(f"source {source_id} is already running")
            self._active.add(source_id)
        try:
            yield
        finally:
            async with self._guard:
                self._active.discard(source_id)


class RedisSourceLock:
    def __init__(self, redis_client: object, ttl_seconds: int = 3600) -> None:
        self.redis, self.ttl_seconds = redis_client, ttl_seconds

    @asynccontextmanager
    async def acquire(self, source_id: str, acquire_timeout: float = 0) -> AsyncIterator[None]:
        del acquire_timeout
        key, token = f"jd:source-lock:{source_id}", uuid4().hex
        acquired = await self.redis.set(key, token, nx=True, ex=self.ttl_seconds)  # type: ignore[attr-defined]
        if not acquired:
            raise SourceAlreadyRunningError(f"source {source_id} is already running")
        try:
            yield
        finally:
            script = (
                "if redis.call('get',KEYS[1]) == ARGV[1] "
                "then return redis.call('del',KEYS[1]) else return 0 end"
            )
            await self.redis.eval(script, 1, key, token)  # type: ignore[attr-defined]
