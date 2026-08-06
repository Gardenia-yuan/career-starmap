import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from app.domain.errors import SourceAlreadyRunningError


class RedisLease:
    def __init__(
        self,
        redis_client: object,
        namespace: str,
        ttl_seconds: int = 300,
        renew_interval: float | None = None,
    ) -> None:
        self.redis = redis_client
        self.namespace = namespace
        self.ttl_seconds = max(1, ttl_seconds)
        self.renew_interval = renew_interval or self.ttl_seconds / 3

    async def _renew(self, key: str, token: str) -> None:
        script = (
            "if redis.call('get',KEYS[1]) == ARGV[1] "
            "then return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end"
        )
        while True:
            await asyncio.sleep(self.renew_interval)
            renewed = await self.redis.eval(  # type: ignore[attr-defined]
                script, 1, key, token, self.ttl_seconds
            )
            if not renewed:
                return

    @asynccontextmanager
    async def acquire(self, resource_id: str) -> AsyncIterator[None]:
        key = f"jd:{self.namespace}-lock:{resource_id}"
        token = uuid4().hex
        acquired = await self.redis.set(  # type: ignore[attr-defined]
            key, token, nx=True, ex=self.ttl_seconds
        )
        if not acquired:
            raise SourceAlreadyRunningError(f"{self.namespace} {resource_id} is already running")
        renewal = asyncio.create_task(self._renew(key, token))
        try:
            yield
        finally:
            renewal.cancel()
            with suppress(asyncio.CancelledError):
                await renewal
            release = (
                "if redis.call('get',KEYS[1]) == ARGV[1] "
                "then return redis.call('del',KEYS[1]) else return 0 end"
            )
            await self.redis.eval(release, 1, key, token)  # type: ignore[attr-defined]
