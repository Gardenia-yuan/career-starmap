import pytest

from app.services.distributed_limiter import DistributedRateLimiter


class FakeRedis:
    def __init__(self, waits: list[int]) -> None:
        self.waits = waits
        self.calls: list[tuple[str, str, int]] = []

    async def eval(self, script, key_count, key, interval_ms):
        self.calls.append((key, str(key_count), int(interval_ms)))
        return self.waits.pop(0)


@pytest.mark.asyncio
async def test_limiter_waits_for_the_shared_redis_slot() -> None:
    redis = FakeRedis([0, 500, 0])
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    limiter = DistributedRateLimiter(redis, sleep=fake_sleep)

    await limiter.acquire("source-1", "api.example.test", 60)
    await limiter.acquire("source-1", "api.example.test", 60)

    assert sleeps == [0.5]
    assert [call[0] for call in redis.calls] == [
        "jd-source-hub:rate:source-1:api.example.test",
        "jd-source-hub:rate:source-1:api.example.test",
        "jd-source-hub:rate:source-1:api.example.test",
    ]
    assert all(call[2] == 1000 for call in redis.calls)
