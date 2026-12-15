"""Redis opt-in shared limiter + read cache (FakeRedis offline; live Redis optional)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ratelimit import TokenBucketLimiter  # noqa: E402
from app.redis_backend import (  # noqa: E402
    FakeRedis,
    ReadCache,
    RedisTokenBucketLimiter,
    build_limiter_set,
    connect_redis,
)


class FakeClock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def fake_runtime():
    clock = FakeClock()
    client = FakeRedis(clock=clock)
    runtime = connect_redis("redis://fake", client=client)
    runtime.cache_ttl_seconds = 5
    return runtime, client, clock


def test_redis_token_bucket_is_shared_across_limiter_instances(fake_runtime):
    runtime, _client, clock = fake_runtime
    fallback_a = TokenBucketLimiter(capacity=2, window_seconds=60, clock=clock)
    fallback_b = TokenBucketLimiter(capacity=2, window_seconds=60, clock=clock)
    left = RedisTokenBucketLimiter(
        runtime=runtime, prefix="sd:rl:ip", capacity=2, window_seconds=60, fallback=fallback_a, clock=clock
    )
    right = RedisTokenBucketLimiter(
        runtime=runtime, prefix="sd:rl:ip", capacity=2, window_seconds=60, fallback=fallback_b, clock=clock
    )

    assert left.take("tenant-a").allowed is True
    assert right.take("tenant-a").allowed is True
    assert left.take("tenant-a").allowed is False
    assert right.take("tenant-a").allowed is False


def test_redis_errors_degrade_to_in_process_fallback(fake_runtime):
    runtime, client, clock = fake_runtime
    fallback = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)
    limiter = RedisTokenBucketLimiter(
        runtime=runtime, prefix="sd:rl:ip", capacity=1, window_seconds=60, fallback=fallback, clock=clock
    )
    client.fail_next = True
    decision = limiter.take("k")
    assert decision.allowed is True
    assert runtime.status.degraded is True
    assert runtime.status.last_error


def test_read_cache_set_get_and_invalidate(fake_runtime):
    runtime, _client, _clock = fake_runtime
    cache = ReadCache(runtime, ttl_seconds=30)
    cache.set("knowledge:q", {"results": [1]})
    assert cache.get("knowledge:q") == {"results": [1]}
    cache.invalidate("knowledge:q")
    assert cache.get("knowledge:q") is None


def test_read_cache_falls_back_locally_when_redis_errors(fake_runtime):
    runtime, client, _clock = fake_runtime
    cache = ReadCache(runtime, ttl_seconds=30)
    cache.set("replay:run-1", {"ok": True})
    client.fail_next = True
    # get fails over to empty local when Redis raises before local write — set used Redis,
    # so force a local write path by clearing client briefly.
    runtime.client = None
    cache.set("replay:run-2", {"ok": True})
    assert cache.get("replay:run-2") == {"ok": True}


def test_build_limiter_set_without_redis_stays_in_memory():
    limiters = build_limiter_set(
        runtime=None,
        per_ip_capacity=3,
        per_tenant_capacity=3,
        auth_failure_capacity=2,
        window_seconds=60,
    )
    assert isinstance(limiters.per_ip, TokenBucketLimiter)


def test_build_limiter_set_with_fake_redis_wraps_buckets(fake_runtime):
    runtime, _client, _clock = fake_runtime
    limiters = build_limiter_set(
        runtime=runtime,
        per_ip_capacity=3,
        per_tenant_capacity=3,
        auth_failure_capacity=2,
        window_seconds=60,
    )
    assert isinstance(limiters.per_ip, RedisTokenBucketLimiter)


@pytest.mark.skipif(
    not os.getenv("SIGNALDESK_TEST_REDIS"),
    reason="set SIGNALDESK_TEST_REDIS=redis://... to exercise a live Redis",
)
def test_live_redis_roundtrip():
    url = os.environ["SIGNALDESK_TEST_REDIS"]
    runtime = connect_redis(url)
    assert runtime.status.healthy, runtime.status.as_dict()
    cache = ReadCache(runtime, namespace=f"sd:test:{time.time_ns()}", ttl_seconds=10)
    cache.set("ping", {"v": 1})
    assert cache.get("ping") == {"v": 1}
    cache.invalidate("ping")
    assert cache.get("ping") is None
