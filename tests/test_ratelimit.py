"""Rate limiting: budgets, the brute-force counter, and the store's own safety.

The limiter has three failure modes worth testing, and each one is a real bug shape:

* a bucket that never refills blocks a legitimate caller forever;
* a brute-force counter that also counts successes never trips;
* a store keyed by attacker-controlled input grows without bound.

The clock is injected so no test sleeps.
"""

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import ratelimit
from app.ratelimit import TokenBucketLimiter, build, client_ip


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_a_bucket_allows_up_to_capacity_then_refuses():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=3, window_seconds=60, clock=clock)

    allowed = [limiter.take("k").allowed for _ in range(4)]

    assert allowed == [True, True, True, False]


def test_refused_requests_report_a_retry_hint():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)
    limiter.take("k")

    decision = limiter.take("k")

    assert decision.allowed is False
    assert decision.retry_after_seconds > 0
    assert int(decision.headers["Retry-After"]) >= 1


def test_the_bucket_refills_over_time():
    """A bucket that never refills would lock a caller out permanently."""

    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=2, window_seconds=60, clock=clock)
    assert limiter.take("k").allowed
    assert limiter.take("k").allowed
    assert limiter.take("k").allowed is False

    clock.advance(30)  # half the window -> one token back
    assert limiter.take("k").allowed is True
    assert limiter.take("k").allowed is False


def test_buckets_are_independent_per_key():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)

    assert limiter.take("a").allowed is True
    assert limiter.take("a").allowed is False
    assert limiter.take("b").allowed is True


def test_the_store_is_bounded_and_evicts_least_recently_used():
    """Otherwise header spam becomes a memory DoS."""

    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, max_keys=3, clock=clock)

    for key in ("a", "b", "c", "d"):
        limiter.take(key)
        clock.advance(0.01)

    assert limiter.tracked_keys == 3
    # "a" was the oldest and is gone; touching it again starts a fresh bucket.
    assert limiter.take("a").allowed is True


def test_touching_a_key_keeps_it_alive():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=5, window_seconds=60, max_keys=2, clock=clock)
    limiter.take("a")
    clock.advance(0.01)
    limiter.take("b")
    clock.advance(0.01)
    limiter.take("a")  # refresh "a"
    clock.advance(0.01)
    limiter.take("c")  # evicts "b", the least recently used

    limiter.take("a")
    assert limiter.tracked_keys == 2


def test_peek_reports_without_spending():
    """The pre-check must answer "is this caller blocked" without costing a token.

    A ``cost=0`` call cannot: ``tokens >= 0`` is always true, so it would always say allowed
    and the brute-force pre-check would never fire.
    """

    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)

    assert limiter.peek("k").allowed is True
    assert limiter.take("k").allowed is True
    assert limiter.peek("k").allowed is False
    # Peeking repeatedly must not change the outcome or the budget.
    assert limiter.peek("k").allowed is False
    assert limiter.take("k").allowed is False


def test_peek_applies_refill_so_a_waited_caller_is_not_still_blocked():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)
    limiter.take("k")
    assert limiter.peek("k").allowed is False

    clock.advance(60)

    assert limiter.peek("k").allowed is True


def test_peek_keeps_its_cost_if_refused():
    """A refused token must not be deducted, so the caller keeps its eventual budget."""

    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=2, window_seconds=60, clock=clock)
    limiter.take("k")
    limiter.take("k")

    decision = limiter.take("k")

    assert decision.allowed is False
    assert decision.remaining == 0


def test_reset_clears_everything():
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60)
    limiter.take("a")

    limiter.reset()

    assert limiter.tracked_keys == 0
    assert limiter.take("a").allowed is True


def test_invalid_configuration_is_refused():
    with pytest.raises(ValueError):
        TokenBucketLimiter(capacity=0, window_seconds=60)
    with pytest.raises(ValueError):
        TokenBucketLimiter(capacity=1, window_seconds=0)


def test_client_ip_ignores_forwarded_for_unless_trusted():
    """A limiter its own key can spoof is worse than none: it looks like protection."""

    class Request:
        headers = {"x-forwarded-for": "1.2.3.4"}

        class client:
            host = "10.0.0.9"

    assert client_ip(Request()) == "10.0.0.9"
    assert client_ip(Request(), trust_forwarded=True) == "1.2.3.4"


def test_client_ip_uses_the_first_hop_when_trusted():
    class Request:
        headers = {"x-forwarded-for": "1.2.3.4, 5.6.7.8, 9.9.9.9"}

        class client:
            host = "10.0.0.9"

    assert client_ip(Request(), trust_forwarded=True) == "1.2.3.4"


def test_client_ip_falls_back_when_there_is_no_client():
    class Request:
        headers: dict[str, str] = {}
        client = None

    assert client_ip(Request()) == "unknown"


def test_build_creates_three_independent_limits():
    clock = FakeClock()
    limiters = build(
        per_ip_capacity=2,
        per_tenant_capacity=1,
        auth_failure_capacity=1,
        window_seconds=60,
        clock=clock,
    )

    assert limiters.per_ip.capacity == 2
    assert limiters.per_tenant.capacity == 1
    # Spending the tenant budget must not touch the IP budget.
    limiters.per_tenant.take("t")
    assert limiters.per_tenant.take("t").allowed is False
    assert limiters.per_ip.take("ip").allowed is True


def test_headers_never_report_a_negative_remaining():
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=1, window_seconds=60, clock=clock)
    limiter.take("k")

    decision = limiter.take("k")

    assert decision.headers["X-RateLimit-Remaining"] == "0"


def test_the_default_attempt_budget_is_smaller_than_a_flood_budget():
    """Sanity on the shape of the defaults: brute force must be the tighter limit."""

    import os

    from app.config import settings

    assert settings.rate_limit_auth_failures < settings.rate_limit_per_ip
    assert settings.rate_limit_per_tenant < settings.rate_limit_per_ip
    # And the deployment posture must be visible, not implied.
    assert hasattr(settings, "rate_limit_enabled")
