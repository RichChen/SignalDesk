"""The two-process drill, as a test.

The drill spawns a real uvicorn process and a real worker process, so it is slow (tens of
seconds) and it belongs in the suite anyway: an assembly that only works when a human
remembers to run a script is not verified.

It is marked ``slow`` and skipped unless ``SIGNALDESK_TEST_DEPLOY_DRILL=1``, because a default
run should stay fast and offline. CI that can afford a minute should set it.

The negative checks are the reason this is a test and not a manual step: a drill that cannot
fail proves nothing, so two of the assertions below deliberately break the deployment and
assert that the drill notices.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from experiments.deploy import drill_negative_check as negative  # noqa: E402
from experiments.deploy import two_process_drill as drill  # noqa: E402

ENV = "SIGNALDESK_TEST_DEPLOY_DRILL"


def _skip_unless_enabled() -> None:
    if os.getenv(ENV, "").strip().lower() not in {"1", "true", "yes", "on"}:
        pytest.skip(f"{ENV} not set; the two-process drill takes ~30s")


@pytest.mark.slow
def test_api_queues_and_a_separate_worker_finishes():
    _skip_unless_enabled()

    result = drill.run()

    assert result["ok"] is True
    # The API must not execute: this is the property a separate worker depends on.
    assert result["run_status_after_api"] == "QUEUED"
    assert result["evidence_after_api"] == 0
    assert result["diagnosis_after_api"] is False
    assert result["queue_before_worker"]["pending"] == 1

    # The worker does execute, and leaves a verifiable chain.
    assert result["run_status_after_worker"] == "AWAITING_APPROVAL"
    assert result["diagnosis_after_worker"] is True
    assert result["chain_valid"] is True
    assert result["queue_after_worker"]["done"] == 1

    # Approval still needs a human, and the API records it.
    assert result["action_after_approve"] == "APPROVED"


@pytest.mark.slow
def test_the_drill_fails_when_the_api_executes_inline():
    """A drill that cannot fail is decoration, so break the deployment on purpose."""

    _skip_unless_enabled()

    assert negative.main() == 0, "the drill passed with an inline-executing API"
