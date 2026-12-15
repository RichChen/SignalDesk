"""Request rate limiting, keyed by caller, with a bounded store.

Two different problems, deliberately handled by two different limits:

**A flood** is many requests from one source. ``per_ip`` handles it before routing, so a
flood never reaches the database or a model call. It applies even when auth is off, because
an unauthenticated deployment is the most exposed one.

**A brute-force attempt** is many *failed* authentications from one source. ``auth_failures``
counts only failures and is much stricter than the general limit. Counting successes here
would let an attacker spend the budget on valid requests and never trip it.

**One tenant starving others** is handled by ``per_tenant``, applied after the key is
verified so it cannot be spoofed by sending a made-up token.

Storage is the part that is easy to get wrong: keying buckets by raw `Authorization` header
lets an attacker create unlimited distinct keys and grow the dict until the process dies.
So buckets are keyed by **verified tenant id** or by **client IP**, and the store has a hard
cap with LRU eviction. The cap is the reason this cannot be memory-DoS'd by header spam.

**What this does not do.** The store is in-process. With N worker processes the effective
limit is roughly N times the configured value, and there is no shared view of a caller's
spend. A strict global limit needs a shared store (Redis, or the database with a
write-per-request cost). That trade-off is stated here rather than papered over.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol


@dataclass(frozen=True)
class Decision:
    """The outcome of asking for a token."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: float

    @property
    def headers(self) -> dict[str, str]:
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
        }
        if not self.allowed:
            # Round up: telling a client to retry in 0.4s makes it retry immediately and
            # waste another request against a bucket that is still empty.
            headers["Retry-After"] = str(max(1, int(self.retry_after_seconds + 0.999)))
        return headers


class TokenBucketLimiter:
    """Token bucket per key, with LRU eviction and a hard cap on tracked keys."""

    def __init__(
        self,
        *,
        capacity: int,
        window_seconds: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.capacity = capacity
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._refill_per_second = capacity / window_seconds
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_seen)
        self._lock = threading.Lock()

    @property
    def tracked_keys(self) -> int:
        with self._lock:
            return len(self._buckets)

    def take(self, key: str, cost: int = 1) -> Decision:
        now = self._clock()
        with self._lock:
            tokens, last_seen = self._buckets.pop(key, (float(self.capacity), now))
            elapsed = max(0.0, now - last_seen)
            tokens = min(float(self.capacity), tokens + elapsed * self._refill_per_second)
            allowed = tokens >= cost
            if allowed:
                tokens -= cost
            retry_after = 0.0 if allowed else (cost - tokens) / self._refill_per_second
            # Re-inserting moves the key to the end of the dict, which is what makes the
            # eviction below least-recently-used.
            self._buckets[key] = (tokens, now)
            self._evict_if_needed()
            return Decision(
                allowed=allowed,
                limit=self.capacity,
                remaining=int(tokens),
                retry_after_seconds=retry_after,
            )

    def _evict_if_needed(self) -> None:
        while len(self._buckets) > self.max_keys:
            # dict preserves insertion order, and every take() re-inserts, so the first key
            # is the least recently used.
            oldest = next(iter(self._buckets))
            del self._buckets[oldest]

    def peek(self, key: str) -> Decision:
        """Report whether a normal request would pass, without spending a token.

        A ``cost=0`` call cannot answer this: ``tokens >= 0`` is always true, so the probe
        would always say "allowed" and the brute-force pre-check would never fire. Refill is
        applied first so a caller who has waited is not still reported as blocked.
        """

        now = self._clock()
        with self._lock:
            tokens, last_seen = self._buckets.get(key, (float(self.capacity), now))
            elapsed = max(0.0, now - last_seen)
            tokens = min(float(self.capacity), tokens + elapsed * self._refill_per_second)
            allowed = tokens >= 1.0
            retry_after = 0.0 if allowed else (1.0 - tokens) / self._refill_per_second
            # Bookkeeping is intentionally not written back: a probe must not extend a key's
            # life or change its budget.
            return Decision(
                allowed=allowed,
                limit=self.capacity,
                remaining=int(tokens),
                retry_after_seconds=retry_after,
            )

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)


class Limiter(Protocol):
    """In-process or shared (Redis) limiter surface used by the HTTP layer."""

    def take(self, key: str, cost: int = 1) -> Decision: ...

    def peek(self, key: str) -> Decision: ...

    def reset(self, key: str | None = None) -> None: ...


@dataclass
class LimiterSet:
    """The three limits this deployment applies, each with its own budget."""

    per_ip: Limiter
    per_tenant: Limiter
    auth_failures: Limiter

    def all(self) -> tuple[Limiter, ...]:
        return (self.per_ip, self.per_tenant, self.auth_failures)

    def reset(self) -> None:
        for limiter in self.all():
            limiter.reset()


def build(
    *,
    per_ip_capacity: int,
    per_tenant_capacity: int,
    auth_failure_capacity: int,
    window_seconds: float,
    max_keys: int = 10_000,
    clock: Callable[[], float] = time.monotonic,
) -> LimiterSet:
    return LimiterSet(
        per_ip=TokenBucketLimiter(
            capacity=per_ip_capacity,
            window_seconds=window_seconds,
            max_keys=max_keys,
            clock=clock,
        ),
        per_tenant=TokenBucketLimiter(
            capacity=per_tenant_capacity,
            window_seconds=window_seconds,
            max_keys=max_keys,
            clock=clock,
        ),
        auth_failures=TokenBucketLimiter(
            capacity=auth_failure_capacity,
            window_seconds=window_seconds,
            max_keys=max_keys,
            clock=clock,
        ),
    )


def client_ip(request: object, *, trust_forwarded: bool = False) -> str:
    """Best-effort caller identity for IP-keyed limits.

    ``X-Forwarded-For`` is **ignored** unless ``trust_forwarded`` is set, because any client
    can send that header. Trusting it by default would let an attacker bypass the IP limit
    entirely by inventing a new address per request — a limiter that its own key can spoof
    is worse than none, since it looks like protection.
    """

    if trust_forwarded:
        header = getattr(request, "headers", {}).get("x-forwarded-for")
        if header:
            return header.split(",")[0].strip() or "unknown"
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    return str(host or "unknown")
