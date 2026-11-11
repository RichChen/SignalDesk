"""Rate limiting through the live app: 429, Retry-After, and the brute-force counter.

The unit tests prove the bucket arithmetic. These prove the wiring, and the wiring is where
rate limiters usually go wrong: a limit that is never reached, a probe that never fires, or
a health endpoint that starts answering 429 and looks like an outage.

Auth and the limit are both switched on for these tests by swapping ``settings``, which
``main`` reads at call time.
"""

import contextlib
import dataclasses
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import main as app_main  # noqa: E402
from app import ratelimit, tenancy  # noqa: E402


@contextlib.contextmanager
def configured(**overrides):
    """Swap the live settings and rebuild the limiters, then restore both."""

    original_settings = app_main.settings
    original_limits = app_main.limiters
    original_stamp = app_main._limiter_settings
    app_main.settings = dataclasses.replace(original_settings, **overrides)
    app_main.limiters = app_main._build_limiters(app_main.settings)
    app_main._limiter_settings = app_main.settings
    try:
        yield app_main.limiters
    finally:
        app_main.settings = original_settings
        app_main.limiters = original_limits
        app_main._limiter_settings = original_stamp


def _client() -> TestClient:
    return TestClient(app_main.app)


def _tenant_key(role: str = "operator") -> tuple[str, str]:
    db = app_main.db
    tenant_id = f"ten-rl-{role}"
    if tenancy.get_tenant(db, tenant_id) is None:
        tenancy.create_tenant(db, name=f"RL {role}", tenant_id=tenant_id)
    return tenant_id, tenancy.issue_key(db, tenant_id=tenant_id, role=role)


def test_a_flood_gets_429_with_a_retry_hint():
    with configured(
        rate_limit_enabled=True,
        rate_limit_per_ip=2,
        rate_limit_per_tenant=100,
        rate_limit_auth_failures=100,
    ):
        client = _client()
        first = client.get("/api/health")  # exempt, must not spend
        codes = [client.get("/api/incidents").status_code for _ in range(3)]

    assert first.status_code == 200
    assert codes == [200, 200, 429]


def test_the_429_carries_retry_after_and_the_limit():
    with configured(
        rate_limit_enabled=True,
        rate_limit_per_ip=1,
        rate_limit_per_tenant=100,
        rate_limit_auth_failures=100,
    ):
        client = _client()
        client.get("/api/incidents")
        response = client.get("/api/incidents")

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1
    assert response.headers["X-RateLimit-Limit"] == "1"


def test_health_is_never_rate_limited():
    """A probe that answers 429 looks like an outage."""

    with configured(
        rate_limit_enabled=True,
        rate_limit_per_ip=1,
        rate_limit_per_tenant=100,
        rate_limit_auth_failures=100,
    ):
        client = _client()
        codes = [client.get("/api/health").status_code for _ in range(5)]

    assert codes == [200] * 5


def test_disabled_by_default_so_the_demo_is_untouched():
    assert app_main.settings.rate_limit_enabled is False


def test_brute_force_attempts_get_429_not_endless_401():
    """Each wrong guess must get more expensive, not stay cheap."""

    with configured(
        rate_limit_enabled=True,
        auth_required=True,
        rate_limit_per_ip=1000,
        rate_limit_per_tenant=1000,
        rate_limit_auth_failures=3,
    ):
        client = _client()
        codes = [
            client.get("/api/incidents", headers={"Authorization": "Bearer sdk.bad.secret"}).status_code
            for _ in range(5)
        ]

    assert codes[:3] == [401, 401, 401]
    assert codes[-1] == 429


def test_one_tenant_cannot_exhaust_another_budget():
    """Per-tenant limiting only exists when there is an identity, so auth must be on."""

    tenant_a, key_a = _tenant_key("operator")
    tenant_b, key_b = _tenant_key("admin")

    with configured(
        rate_limit_enabled=True,
        auth_required=True,
        rate_limit_per_ip=1000,
        rate_limit_per_tenant=2,
        rate_limit_auth_failures=1000,
    ):
        client = _client()
        a_codes = [
            client.get("/api/incidents", headers={"Authorization": f"Bearer {key_a}"}).status_code
            for _ in range(4)
        ]
        b_code = client.get(
            "/api/incidents", headers={"Authorization": f"Bearer {key_b}"}
        ).status_code

    assert a_codes[-1] == 429, a_codes
    assert b_code == 200, "tenant B must not inherit tenant A's exhausted budget"


def test_without_auth_there_is_no_tenant_budget_to_apply():
    """Documents the limit of this layer rather than pretending it covers the demo mode."""

    with configured(
        rate_limit_enabled=True,
        auth_required=False,
        rate_limit_per_ip=1000,
        rate_limit_per_tenant=1,
        rate_limit_auth_failures=1000,
    ):
        client = _client()
        codes = [client.get("/api/incidents").status_code for _ in range(3)]

    # Anonymous callers are bounded by the IP limit only, which is why auth-off mode must
    # never be the production posture.
    assert codes == [200, 200, 200]


def test_a_valid_token_does_not_spend_the_failure_budget():
    """Counting successes would let an attacker hide behind valid traffic."""

    _, key = _tenant_key("operator")

    with configured(
        rate_limit_enabled=True,
        auth_required=True,
        rate_limit_per_ip=1000,
        rate_limit_per_tenant=1000,
        rate_limit_auth_failures=1,
    ):
        client = _client()
        good = [
            client.get("/api/incidents", headers={"Authorization": f"Bearer {key}"}).status_code
            for _ in range(3)
        ]
        bad = client.get(
            "/api/incidents", headers={"Authorization": "Bearer sdk.bad.secret"}
        ).status_code

    assert good == [200, 200, 200]
    assert bad == 401
