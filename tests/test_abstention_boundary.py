from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.model_provider import SynthesisResult, abstention_reason


class Provider:
    name = "boundary-test"

    def __init__(self, diagnosis: str, confidence: float):
        self.diagnosis = diagnosis
        self.confidence = confidence

    def synthesize(self, incident, observations, runbooks):
        return SynthesisResult(
            diagnosis=self.diagnosis,
            confidence=self.confidence,
            citations=[book["id"] for book in runbooks[:1]],
        )


class Settings:
    memory_in_diagnosis = False
    abstention_policy = "abstain"
    abstention_confidence_floor = 0.45


def _run(tmp_path: Path, provider: Provider, settings=Settings()):
    db = Database(tmp_path / "abstention.db")
    seed_demo(db)
    db.create_run(
        {
            "id": "run-abstain",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    engine = InvestigationEngine(
        db,
        sleeper=lambda _: None,
        provider=provider,
        settings=settings,
    )
    engine.run("run-abstain")
    return db


def test_opt_in_low_confidence_stops_before_action(tmp_path: Path):
    db = _run(tmp_path, Provider("Evidence is insufficient to identify a cause.", 0.44))

    run = db.get_run("run-abstain")
    assert run["status"] == "ABSTAINED"
    assert db.get_incident("inc-001")["status"] == "ABSTAINED"
    assert db.list_actions("inc-001") == []
    assert any(item["kind"] == "abstention" for item in db.list_timeline("inc-001", "run-abstain"))
    assert db.list_policy_decisions("inc-001", "run-abstain")[0]["done"] is True
    assert db.verify_evidence_chain("inc-001")["valid"] is True


def test_default_policy_keeps_historical_action_flow(tmp_path: Path):
    class DefaultSettings:
        memory_in_diagnosis = False
        abstention_policy = ""

    db = _run(tmp_path, Provider("Evidence is insufficient to identify a cause.", 0.44), DefaultSettings())

    assert db.get_run("run-abstain")["status"] == "AWAITING_APPROVAL"
    assert len(db.list_actions("inc-001")) == 1


@pytest.mark.parametrize("policy", ["", "abstain"])
@pytest.mark.parametrize("citations", [[], ["missing-source"]], ids=["empty", "unknown"])
def test_actions_require_an_accepted_citation(tmp_path, policy, citations):
    class UncitedProvider:
        name = "uncited"

        def synthesize(self, incident, observations, runbooks):
            return SynthesisResult(diagnosis="A rollout caused the outage.", confidence=0.97, citations=citations)

    db = _run(tmp_path, UncitedProvider(), SimpleNamespace(abstention_policy=policy))

    assert db.get_run("run-abstain")["status"] == "ABSTAINED"
    assert db.get_incident("inc-001")["status"] == "ABSTAINED"
    assert db.list_actions("inc-001") == []
    events = db.list_timeline("inc-001", "run-abstain")
    rejection = next(event["metadata"] for event in events if event["kind"] == "abstention")
    assert rejection["policy"] == "citation_gate"
    decision = db.list_policy_decisions("inc-001", "run-abstain")[0]
    assert decision["done"] is True
    assert decision["outcome"]["reason"] == rejection["reason"]


def test_high_confidence_explicit_refusal_is_still_abstention(tmp_path: Path):
    db = _run(tmp_path, Provider("The cause is unclear; more evidence is needed.", 0.88))

    assert db.get_run("run-abstain")["status"] == "ABSTAINED"
    assert db.list_actions("inc-001") == []


def test_abstention_reason_has_no_false_positive_monitor_marker():
    result = SynthesisResult(diagnosis="Monitor the service and schedule a follow-up check.", confidence=0.74)
    assert abstention_reason(result) is None
