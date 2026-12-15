"""Opt-in Redis backend for shared rate limits and short-TTL read caches.

Default deployments leave ``SIGNALDESK_REDIS_URL`` empty and keep the in-process
``TokenBucketLimiter`` (G-28). When a URL is set, limiters and hot read caches
share state across workers. Redis errors degrade to local fallbacks and are
reported on ``/api/health`` — they must never take the API down silently.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .ratelimit import Decision, LimiterSet, TokenBucketLimiter

# Atomic token-bucket: refill, spend, return allowed/remaining/retry_after.
_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
local window = tonumber(ARGV[5])
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then
  tokens = capacity
  ts = now
end
local elapsed = now - ts
if elapsed < 0 then elapsed = 0 end
tokens = math.min(capacity, tokens + elapsed * refill)
local allowed = 0
local retry = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry = (cost - tokens) / refill
end
redis.call('HMSET', key, 'tokens', tokens, 'ts', now)
redis.call('PEXPIRE', key, math.floor(window * 2000))
return {allowed, tokens, retry}
"""


class RedisClient(Protocol):
    def ping(self) -> Any: ...

    def get(self, key: str) -> Any: ...

    def setex(self, key: str, time: int, value: str) -> Any: ...

    def delete(self, *keys: str) -> Any: ...

    def scan_iter(self, match: str | None = None, count: int | None = None): ...

    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any: ...

    def hgetall(self, key: str) -> dict[str, Any]: ...

    def hset(self, key: str, mapping: dict[str, Any]) -> Any: ...

    def pexpire(self, key: str, milliseconds: int) -> Any: ...


class FakeRedis:
    """Minimal in-memory Redis stand-in for offline unit tests."""

    def __init__(self, *, clock: Callable[[], float] | None = None):
        self._clock = clock or time.monotonic
        self._kv: dict[str, tuple[str, float | None]] = {}
        self._hashes: dict[str, dict[str, str]] = {}
        self._hash_expiry: dict[str, float | None] = {}
        self._lock = threading.Lock()
        self.fail_next = False

    def _expire_kv(self, key: str) -> None:
        item = self._kv.get(key)
        if item is None:
            return
        _, expires = item
        if expires is not None and self._clock() >= expires:
            del self._kv[key]

    def _expire_hash(self, key: str) -> None:
        expires = self._hash_expiry.get(key)
        if expires is not None and self._clock() >= expires:
            self._hashes.pop(key, None)
            self._hash_expiry.pop(key, None)

    def _check(self) -> None:
        if self.fail_next:
            self.fail_next = False
            raise ConnectionError("fake redis unavailable")

    def ping(self) -> bool:
        self._check()
        return True

    def get(self, key: str) -> str | None:
        self._check()
        with self._lock:
            self._expire_kv(key)
            item = self._kv.get(key)
            return None if item is None else item[0]

    def setex(self, key: str, time: int, value: str) -> bool:
        self._check()
        with self._lock:
            self._kv[key] = (str(value), self._clock() + float(time))
            return True

    def delete(self, *keys: str) -> int:
        self._check()
        removed = 0
        with self._lock:
            for key in keys:
                if key in self._kv:
                    del self._kv[key]
                    removed += 1
                if key in self._hashes:
                    del self._hashes[key]
                    self._hash_expiry.pop(key, None)
                    removed += 1
        return removed

    def scan_iter(self, match: str | None = None, count: int | None = None):
        self._check()
        prefix = None
        suffix = None
        if match:
            if match.endswith("*") and "*" not in match[:-1]:
                prefix = match[:-1]
            elif match.startswith("*") and "*" not in match[1:]:
                suffix = match[1:]
        with self._lock:
            keys = list(self._kv) + list(self._hashes)
        for key in keys:
            if prefix is not None and not key.startswith(prefix):
                continue
            if suffix is not None and not key.endswith(suffix):
                continue
            if match and prefix is None and suffix is None and key != match and "*" in match:
                # naive glob: only support a single trailing/leading star above
                continue
            yield key

    def hgetall(self, key: str) -> dict[str, str]:
        self._check()
        with self._lock:
            self._expire_hash(key)
            return dict(self._hashes.get(key, {}))

    def hset(self, key: str, mapping: dict[str, Any]) -> int:
        self._check()
        with self._lock:
            bucket = self._hashes.setdefault(key, {})
            for field, value in mapping.items():
                bucket[str(field)] = str(value)
            return len(mapping)

    def pexpire(self, key: str, milliseconds: int) -> bool:
        self._check()
        with self._lock:
            if key not in self._hashes and key not in self._kv:
                return False
            deadline = self._clock() + (milliseconds / 1000.0)
            if key in self._hashes:
                self._hash_expiry[key] = deadline
            if key in self._kv:
                value, _ = self._kv[key]
                self._kv[key] = (value, deadline)
            return True

    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> list[float]:
        """Execute the token-bucket script against local hashes (test path only)."""

        self._check()
        if "tokens" not in script:
            raise NotImplementedError("FakeRedis only implements the token-bucket script")
        key = str(keys_and_args[0])
        capacity = float(keys_and_args[numkeys])
        refill = float(keys_and_args[numkeys + 1])
        now = float(keys_and_args[numkeys + 2])
        cost = float(keys_and_args[numkeys + 3])
        window = float(keys_and_args[numkeys + 4])
        with self._lock:
            self._expire_hash(key)
            data = self._hashes.get(key, {})
            tokens = float(data["tokens"]) if "tokens" in data else capacity
            ts = float(data["ts"]) if "ts" in data else now
            elapsed = max(0.0, now - ts)
            tokens = min(capacity, tokens + elapsed * refill)
            allowed = 0.0
            retry = 0.0
            if tokens >= cost:
                tokens -= cost
                allowed = 1.0
            else:
                retry = (cost - tokens) / refill if refill else 0.0
            self._hashes[key] = {"tokens": str(tokens), "ts": str(now)}
            self._hash_expiry[key] = self._clock() + (window * 2.0)
            return [allowed, tokens, retry]


@dataclass
class RedisStatus:
    configured: bool = False
    healthy: bool = False
    backend: str = "memory"
    last_error: str | None = None
    degraded: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "healthy": self.healthy,
            "backend": self.backend,
            "degraded": self.degraded,
            "last_error": self.last_error,
        }


@dataclass
class RedisRuntime:
    client: RedisClient | None = None
    status: RedisStatus = field(default_factory=RedisStatus)
    cache_ttl_seconds: float = 5.0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def mark_ok(self) -> None:
        with self._lock:
            self.status.healthy = True
            self.status.degraded = False
            self.status.last_error = None

    def mark_error(self, exc: BaseException) -> None:
        with self._lock:
            self.status.healthy = False
            self.status.degraded = True
            self.status.last_error = str(exc)[:200]


def connect_redis(url: str, *, client: RedisClient | None = None) -> RedisRuntime:
    runtime = RedisRuntime()
    if client is not None:
        runtime.client = client
        runtime.status = RedisStatus(configured=True, healthy=True, backend="fake")
        return runtime
    if not url.strip():
        return runtime
    runtime.status.configured = True
    runtime.status.backend = "redis"
    try:
        import redis as redis_lib
    except ImportError as exc:
        runtime.mark_error(RuntimeError(f"redis package not installed: {exc}"))
        return runtime
    try:
        client_obj = redis_lib.Redis.from_url(url, decode_responses=True)
        client_obj.ping()
        runtime.client = client_obj
        runtime.mark_ok()
    except Exception as exc:  # pragma: no cover - depends on live Redis
        runtime.mark_error(exc)
    return runtime


class RedisTokenBucketLimiter:
    """Shared token bucket backed by Redis Lua (falls back to in-process on errors)."""

    def __init__(
        self,
        *,
        runtime: RedisRuntime,
        prefix: str,
        capacity: int,
        window_seconds: float,
        fallback: TokenBucketLimiter,
        clock: Callable[[], float] = time.time,
    ):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.runtime = runtime
        self.prefix = prefix
        self.capacity = capacity
        self.window_seconds = window_seconds
        self._refill_per_second = capacity / window_seconds
        self.fallback = fallback
        self._clock = clock

    def take(self, key: str, cost: int = 1) -> Decision:
        client = self.runtime.client
        if client is None:
            return self.fallback.take(key, cost=cost)
        redis_key = f"{self.prefix}:{key}"
        try:
            allowed, tokens, retry = client.eval(
                _TOKEN_BUCKET_LUA,
                1,
                redis_key,
                self.capacity,
                self._refill_per_second,
                self._clock(),
                cost,
                self.window_seconds,
            )
            self.runtime.mark_ok()
            return Decision(
                allowed=bool(int(allowed)),
                limit=self.capacity,
                remaining=int(float(tokens)),
                retry_after_seconds=float(retry),
            )
        except Exception as exc:
            self.runtime.mark_error(exc)
            return self.fallback.take(key, cost=cost)

    def peek(self, key: str) -> Decision:
        # Peek is best-effort: use fallback semantics when Redis is unavailable so
        # auth-failure pre-checks never raise.
        client = self.runtime.client
        if client is None:
            return self.fallback.peek(key)
        redis_key = f"{self.prefix}:{key}"
        try:
            data = client.hgetall(redis_key)
            now = self._clock()
            if not data:
                return Decision(True, self.capacity, self.capacity, 0.0)
            tokens = float(data.get("tokens", self.capacity))
            ts = float(data.get("ts", now))
            tokens = min(self.capacity, tokens + max(0.0, now - ts) * self._refill_per_second)
            allowed = tokens >= 1.0
            retry = 0.0 if allowed else (1.0 - tokens) / self._refill_per_second
            self.runtime.mark_ok()
            return Decision(allowed, self.capacity, int(tokens), retry)
        except Exception as exc:
            self.runtime.mark_error(exc)
            return self.fallback.peek(key)

    def reset(self, key: str | None = None) -> None:
        self.fallback.reset(key)
        client = self.runtime.client
        if client is None:
            return
        try:
            if key is None:
                for item in list(client.scan_iter(match=f"{self.prefix}:*", count=100)):
                    client.delete(item)
            else:
                client.delete(f"{self.prefix}:{key}")
            self.runtime.mark_ok()
        except Exception as exc:
            self.runtime.mark_error(exc)


class ReadCache:
    """Short-TTL JSON cache for hot read endpoints; write paths call ``invalidate``."""

    def __init__(self, runtime: RedisRuntime, *, namespace: str = "sd:cache", ttl_seconds: float = 5.0):
        self.runtime = runtime
        self.namespace = namespace
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self._local: dict[str, tuple[Any, float]] = {}
        self._lock = threading.Lock()

    def _full_key(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    def get(self, key: str) -> Any | None:
        if self.ttl_seconds <= 0:
            return None
        full = self._full_key(key)
        client = self.runtime.client
        if client is not None:
            try:
                raw = client.get(full)
                self.runtime.mark_ok()
                if raw is None:
                    return None
                return json.loads(raw)
            except Exception as exc:
                self.runtime.mark_error(exc)
        now = time.monotonic()
        with self._lock:
            item = self._local.get(full)
            if item is None:
                return None
            value, expires = item
            if expires < now:
                del self._local[full]
                return None
            return value

    def set(self, key: str, value: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        full = self._full_key(key)
        client = self.runtime.client
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        if client is not None:
            try:
                client.setex(full, max(1, int(self.ttl_seconds)), encoded)
                self.runtime.mark_ok()
                return
            except Exception as exc:
                self.runtime.mark_error(exc)
        with self._lock:
            self._local[full] = (value, time.monotonic() + self.ttl_seconds)

    def invalidate(self, *keys: str) -> None:
        full_keys = [self._full_key(key) for key in keys]
        client = self.runtime.client
        if client is not None:
            try:
                if full_keys:
                    client.delete(*full_keys)
                self.runtime.mark_ok()
            except Exception as exc:
                self.runtime.mark_error(exc)
        with self._lock:
            for full in full_keys:
                self._local.pop(full, None)

    def invalidate_prefix(self, prefix: str) -> None:
        full_prefix = self._full_key(prefix)
        client = self.runtime.client
        if client is not None:
            try:
                for key in list(client.scan_iter(match=f"{full_prefix}*", count=100)):
                    client.delete(key)
                self.runtime.mark_ok()
            except Exception as exc:
                self.runtime.mark_error(exc)
        with self._lock:
            for key in [item for item in self._local if item.startswith(full_prefix)]:
                del self._local[key]


def build_limiter_set(
    *,
    runtime: RedisRuntime | None,
    per_ip_capacity: int,
    per_tenant_capacity: int,
    auth_failure_capacity: int,
    window_seconds: float,
    max_keys: int = 10_000,
    clock: Callable[[], float] | None = None,
) -> LimiterSet:
    """Build limiters; use Redis when the runtime has a live client, else memory."""

    from . import ratelimit

    mono = time.monotonic
    wall = time.time
    memory = ratelimit.build(
        per_ip_capacity=per_ip_capacity,
        per_tenant_capacity=per_tenant_capacity,
        auth_failure_capacity=auth_failure_capacity,
        window_seconds=window_seconds,
        max_keys=max_keys,
        clock=clock or mono,
    )
    if runtime is None or runtime.client is None:
        return memory

    def wrap(prefix: str, limiter: TokenBucketLimiter) -> RedisTokenBucketLimiter:
        return RedisTokenBucketLimiter(
            runtime=runtime,
            prefix=prefix,
            capacity=limiter.capacity,
            window_seconds=window_seconds,
            fallback=limiter,
            clock=wall if clock is None else clock,
        )

    return LimiterSet(
        per_ip=wrap("sd:rl:ip", memory.per_ip),  # type: ignore[arg-type]
        per_tenant=wrap("sd:rl:tenant", memory.per_tenant),  # type: ignore[arg-type]
        auth_failures=wrap("sd:rl:auth", memory.auth_failures),  # type: ignore[arg-type]
    )
