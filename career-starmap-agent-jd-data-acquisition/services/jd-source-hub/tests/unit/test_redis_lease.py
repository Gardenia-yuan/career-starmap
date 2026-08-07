import asyncio

import pytest

from app.domain.errors import SourceAlreadyRunningError
from app.services.redis_lease import RedisLease


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.renewals = 0

    async def set(self, key: str, token: str, nx: bool, ex: int) -> bool:
        del ex
        if nx and key in self.values:
            return False
        self.values[key] = token
        return True

    async def eval(self, script: str, count: int, key: str, token: str, *args) -> int:
        del count, args
        if self.values.get(key) != token:
            return 0
        if "expire" in script:
            self.renewals += 1
            return 1
        self.values.pop(key, None)
        return 1


@pytest.mark.asyncio
async def test_redis_lease_renews_while_owned_and_releases_after_exit() -> None:
    redis = FakeRedis()
    lease = RedisLease(redis, "upload", ttl_seconds=3, renew_interval=0.001)

    async with lease.acquire("upload-1"):
        for _ in range(20):
            if redis.renewals:
                break
            await asyncio.sleep(0.01)
        assert "jd:upload-lock:upload-1" in redis.values
        assert redis.renewals > 0

    assert "jd:upload-lock:upload-1" not in redis.values


@pytest.mark.asyncio
async def test_redis_lease_never_releases_a_replacement_owner() -> None:
    redis = FakeRedis()
    lease = RedisLease(redis, "upload", ttl_seconds=30, renew_interval=10)

    async with lease.acquire("upload-1"):
        redis.values["jd:upload-lock:upload-1"] = "replacement-owner"

    assert redis.values["jd:upload-lock:upload-1"] == "replacement-owner"


@pytest.mark.asyncio
async def test_redis_lease_rejects_a_concurrent_owner() -> None:
    redis = FakeRedis()
    redis.values["jd:upload-lock:upload-1"] = "existing-owner"

    with pytest.raises(SourceAlreadyRunningError):
        async with RedisLease(redis, "upload").acquire("upload-1"):
            raise AssertionError("unreachable")
