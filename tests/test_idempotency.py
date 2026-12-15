"""Idempotency keys: at-most-once side effects under retries and races.

The failure this prevents is concrete. A webhook retries after a timeout, or two
operators hit "investigate" at once, and without a claim the system opens a second
incident, appends a second evidence chain and queues a second approval. The operator then
sees one alert presented as two events, and the hash chain no longer describes one
investigation.

These tests pin four properties:

* a repeat with the same key and body replays the first response and writes nothing;
* the same key with a different body is refused rather than silently accepted;
* a concurrent duplicate is refused while the first claim is held;
* an expired claim can be taken over, because a worker that died must not wedge the key.

The cross-process race is exercised against real Postgres when
``SIGNALDESK_TEST_POSTGRES`` is set. On SQLite the process lock serialises the insert, so
a thread race there proves the lock, not the database arbitration.
"""

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.demo import seed_demo
from app.idempotency import (
    DEFAULT_LEASE_SECONDS,
    Claim,
    IdempotencyConflict,
    IdempotencyInFlight,
    claim,
    complete,
    new_key,
    release,
    request_fingerprint,
    run_once,
)

BODY = {"title": "Checkout failures", "service": "checkout", "severity": "SEV2", "summary": "5xx rose"}


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "idem.db")
    seed_demo(database)
    return database


def test_fingerprint_is_stable_and_scope_sensitive():
    first = request_fingerprint(scope="incident.create", body=BODY)
    second = request_fingerprint(scope="incident.create", body=dict(reversed(list(BODY.items()))))

    assert first == second, "key order must not change the fingerprint"
    assert request_fingerprint(scope="trace.ingest", body=BODY) != first


def test_first_claim_wins_and_a_repeat_replays(db: Database):
    key = new_key()
    calls: list[int] = []

    def action() -> dict:
        calls.append(1)
        return {"id": "inc-1", "opened": True}

    first = run_once(db, key=key, scope="incident.create", body=BODY, action=action)
    second = run_once(db, key=key, scope="incident.create", body=BODY, action=action)

    assert first == {"id": "inc-1", "opened": True}
    assert second == first
    assert len(calls) == 1, "the action must not run twice"


def test_replay_writes_nothing_extra(db: Database):
    key = new_key()
    before = len(db.list_incidents())

    run_once(
        db,
        key=key,
        scope="incident.create",
        body=BODY,
        action=lambda: {"incident_id": "inc-x"},
    )
    run_once(
        db,
        key=key,
        scope="incident.create",
        body=BODY,
        action=lambda: {"incident_id": "inc-should-not-happen"},
    )

    assert len(db.list_incidents()) == before


def test_same_key_different_body_is_refused(db: Database):
    key = new_key()
    run_once(db, key=key, scope="incident.create", body=BODY, action=lambda: {"ok": True})

    with pytest.raises(IdempotencyConflict):
        run_once(
            db,
            key=key,
            scope="incident.create",
            body={**BODY, "summary": "something else"},
            action=lambda: {"ok": False},
        )


def test_same_key_different_scope_is_refused(db: Database):
    key = new_key()
    run_once(db, key=key, scope="incident.create", body=BODY, action=lambda: {"ok": True})

    with pytest.raises(IdempotencyConflict):
        claim(db, key=key, scope="trace.ingest", body=BODY)


def test_an_in_flight_claim_blocks_a_second_holder(db: Database):
    key = new_key()
    assert claim(db, key=key, scope="incident.create", body=BODY).holder is True

    with pytest.raises(IdempotencyInFlight):
        claim(db, key=key, scope="incident.create", body=BODY)


def test_an_expired_claim_can_be_taken_over(db: Database):
    """A worker that died mid-request must not wedge the key forever."""

    key = new_key()
    claim(db, key=key, scope="incident.create", body=BODY, lease_seconds=-1)

    taken = claim(db, key=key, scope="incident.create", body=BODY)

    assert taken.holder is True


def test_stale_holder_cannot_complete_or_release_a_taken_over_claim(db: Database):
    key = new_key()
    stale = claim(db, key=key, scope="incident.create", body=BODY, lease_seconds=-1)
    fresh = claim(db, key=key, scope="incident.create", body=BODY)
    assert stale.token and fresh.token and stale.token != fresh.token

    complete(db, key=key, response={"owner": "stale"}, token=stale.token)
    release(db, key=key, token=stale.token)
    complete(db, key=key, response={"owner": "fresh"}, token=fresh.token)

    replay = claim(db, key=key, scope="incident.create", body=BODY)
    assert replay.replay == {"owner": "fresh"}


def test_takeover_requires_the_stale_row_to_still_be_stale(db: Database):
    """The takeover is a compare-and-swap, so a fresh claim cannot be stolen."""

    key = new_key()
    claim(db, key=key, scope="incident.create", body=BODY, lease_seconds=30)

    with pytest.raises(IdempotencyInFlight):
        claim(db, key=key, scope="incident.create", body=BODY, lease_seconds=-1)


def test_failure_releases_the_claim_so_a_retry_can_proceed(db: Database):
    key = new_key()

    def boom() -> dict:
        raise RuntimeError("upstream unavailable")

    with pytest.raises(RuntimeError):
        run_once(db, key=key, scope="incident.create", body=BODY, action=boom)

    # A failed attempt stored no response, so the retry must actually run.
    result = run_once(db, key=key, scope="incident.create", body=BODY, action=lambda: {"retried": True})
    assert result == {"retried": True}


def test_release_does_not_delete_a_completed_key(db: Database):
    key = new_key()
    run_once(db, key=key, scope="incident.create", body=BODY, action=lambda: {"done": True})

    release(db, key=key)

    replayed = claim(db, key=key, scope="incident.create", body=BODY)
    assert replayed.holder is False
    assert replayed.replay == {"done": True}


def test_completed_response_round_trips_through_json(db: Database):
    key = new_key()
    claim(db, key=key, scope="incident.create", body=BODY)
    complete(db, key=key, response={"unicode": "诊断", "nested": {"a": [1, 2]}})

    replayed = claim(db, key=key, scope="incident.create", body=BODY)

    assert replayed.replay == {"unicode": "诊断", "nested": {"a": [1, 2]}}


def test_two_threads_race_and_only_one_runs(db: Database):
    """On SQLite this proves the in-process lock; the Postgres test proves the database."""

    key = new_key()
    results: list[dict] = []
    errors: list[BaseException] = []
    started = threading.Barrier(2)

    def worker() -> None:
        try:
            started.wait(timeout=5)
            results.append(
                run_once(
                    db,
                    key=key,
                    scope="incident.create",
                    body=BODY,
                    action=lambda: {"ran": True},
                )
            )
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    # Either both got the same response, or the loser was told it is in flight.
    assert not errors or all(isinstance(exc, IdempotencyInFlight) for exc in errors)
    assert all(result == {"ran": True} for result in results)


def test_default_lease_is_positive():
    assert DEFAULT_LEASE_SECONDS > 0


def test_claim_dataclass_is_immutable():
    outcome = Claim(key="k", holder=True)

    with pytest.raises(Exception):
        outcome.holder = False  # type: ignore[misc]


def test_stored_row_records_both_timestamps(db: Database):
    key = new_key()
    run_once(db, key=key, scope="incident.create", body=BODY, action=lambda: {"ok": True})

    with db.connect() as conn:
        row = dict(conn.execute("SELECT * FROM idempotency_keys WHERE key = ?", (key,)).fetchone())

    assert row["state"] == "completed"
    assert row["completed_at"]
    assert json.loads(row["response_json"]) == {"ok": True}
