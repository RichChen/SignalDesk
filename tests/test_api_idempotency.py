"""HTTP-level idempotency: what an external caller actually experiences.

The unit tests prove the claim table behaves. These prove the endpoints use it, because
a correct mechanism that is not wired is indistinguishable from no mechanism at all.

The endpoint functions are called directly with the schema objects rather than through
TestClient: the app builds its own database at import time, and pointing it at a temp file
per test would need a settings reload that other tests would see.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")

from app.main import IncidentIn, create_incident, investigate  # noqa: E402
from app.investigator import RunAlreadyActive  # noqa: E402
from app import main as app_main  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402
from starlette.responses import Response  # noqa: E402

BODY = IncidentIn(
    title="Queue depth alert",
    service="queue-consumer",
    severity="SEV2",
    summary="consumer lag doubled",
)


def _response() -> Response:
    return Response()


def test_same_key_returns_the_same_incident():
    key = "test-http-idem-1"
    first = create_incident(BODY, _response(), idempotency_key=key, principal=None)
    second = create_incident(BODY, _response(), idempotency_key=key, principal=None)

    assert first["id"] == second["id"]
    assert first["title"] == "Queue depth alert"


def test_different_key_creates_a_different_incident():
    first = create_incident(BODY, _response(), idempotency_key="test-http-idem-a", principal=None)
    second = create_incident(BODY, _response(), idempotency_key="test-http-idem-b", principal=None)

    assert first["id"] != second["id"]


def test_reused_key_with_a_different_body_is_a_409():
    key = "test-http-idem-conflict"
    create_incident(BODY, _response(), idempotency_key=key, principal=None)

    with pytest.raises(fastapi.HTTPException) as excinfo:
        create_incident(
            IncidentIn(
                title="Different title",
                service="queue-consumer",
                severity="SEV2",
                summary="consumer lag doubled",
            ),
            _response(),
            idempotency_key=key,
            principal=None,
        )

    assert excinfo.value.status_code == 409


def test_no_key_still_works_and_says_so_in_a_header():
    response = _response()
    incident = create_incident(BODY, response, idempotency_key=None, principal=None)

    assert incident["id"].startswith("inc-")
    assert "not deduplicated" in response.headers["X-Idempotency-Hint"]


def test_no_key_does_not_write_an_idempotency_row():
    """A throwaway row per request would grow the table without ever replaying."""

    before = _count_keys()
    create_incident(BODY, _response(), idempotency_key=None, principal=None)

    assert _count_keys() == before


def _count_keys() -> int:
    with app_main.db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) AS n FROM idempotency_keys").fetchone()["n"])


def test_investigate_refuses_a_second_active_run():
    """The endpoint must surface the guard as 409, not as a second FSM walk.

    The active run is inserted directly rather than started, so this asserts the endpoint
    wiring without racing a background thread that is still walking the FSM.
    """

    import uuid

    # A unique incident per run: the app-level database persists across tests in a
    # session, so a fixed id would collide with the QUEUED row left by the previous run.
    suffix = uuid.uuid4().hex[:8]
    incident_id = f"inc-idem-active-{suffix}"
    run_id = f"run-idem-active-{suffix}"
    app_main.db.insert_incident(
        {
            "id": incident_id,
            "title": "Active run guard",
            "service": "queue-consumer",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "tests the one-active-run guard",
            "source": "test",
            "payload": {},
        }
    )
    assert app_main.db.create_run_if_idle(
        {
            "id": run_id,
            "incident_id": incident_id,
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )

    with pytest.raises(fastapi.HTTPException) as excinfo:
        investigate(incident_id, None, principal=None)  # type: ignore[arg-type]

    assert excinfo.value.status_code == 409
    assert excinfo.value.detail["run_id"] == run_id

