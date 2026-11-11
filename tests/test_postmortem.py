"""Postmortem generation: cited, self-verifying, and honest about what it cannot check.

The generator exists because the evidence chain had only one consumer — the incident it was
collected for. A postmortem is the second use, and it is only worth having if every sentence can
be traced back to a row.

The properties tested here are the ones that separate a cited report from a plausible one:

* every evidence finding resolves to a row in **this incident's** chain;
* a finding with no citation is recorded as unresolved, not silently dropped;
* a citation pointing at another incident's evidence is rejected;
* the verification is independent of the report's own labels — it re-resolves against the DB;
* the generator makes no model call and therefore cannot drift from the record.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import postmortem as pm
from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine


def _completed_incident(tmp_path: Path, incident_id: str = "inc-001") -> tuple[Database, str]:
    """Run one investigation synchronously so the timeline and chain are real."""

    db = Database(tmp_path / "pm.db")
    seed_demo(db)
    engine = InvestigationEngine(db, sleeper=lambda _: None, dispatch="queue")
    run = engine.start(incident_id)
    engine.run(run["id"])
    return db, run["id"]


def test_report_cites_every_evidence_row(tmp_path: Path):
    db, run_id = _completed_incident(tmp_path)

    report = pm.generate(db, "inc-001", run_id)

    rows = db.list_evidence("inc-001", run_id)
    assert report["stats"]["evidence_rows"] == len(rows)
    assert report["stats"]["unresolved"] == 0
    for entry in report["evidence"]:
        assert entry["evidence_ids"], entry["text"]
        assert entry["state"] == pm.ENTAILMENT_UNCHECKED


def test_report_verifies_against_the_record(tmp_path: Path):
    db, run_id = _completed_incident(tmp_path)

    report = pm.generate(db, "inc-001", run_id)

    assert pm.verify(report, db, "inc-001") == []


def test_a_citation_outside_the_chain_is_caught(tmp_path: Path):
    """Verification must re-resolve ids, not trust the report's own labels."""

    db, run_id = _completed_incident(tmp_path)
    report = pm.generate(db, "inc-001", run_id)
    report["evidence"].append(
        {
            "text": "fabricated finding",
            "evidence_ids": ["999999"],
            "state": pm.ENTAILMENT_UNCHECKED,
            "detail": "",
        }
    )

    problems = pm.verify(report, db, "inc-001")

    assert any("not in this incident's chain" in item for item in problems)


def test_an_uncited_finding_is_reported_not_dropped(tmp_path: Path):
    """A dropped claim is indistinguishable from a claim never made."""

    db, run_id = _completed_incident(tmp_path)
    report = pm.generate(db, "inc-001", run_id)
    report["evidence"].append(
        {"text": "unsupported claim", "evidence_ids": [], "state": pm.ENTAILMENT_UNCHECKED}
    )

    problems = pm.verify(report, db, "inc-001")

    assert any("no citation" in item for item in problems)


def test_another_incidents_evidence_is_not_accepted(tmp_path: Path):
    """Isolation inside the generator: an id from a different incident is not evidence here."""

    db, run_id = _completed_incident(tmp_path)
    db.insert_incident(
        {
            "id": "inc-other",
            "title": "other",
            "service": "checkout",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "s",
            "source": "test",
            "payload": {},
        }
    )
    foreign = db.add_evidence(
        {
            "incident_id": "inc-other",
            "run_id": None,
            "source": "metrics",
            "claim": "belongs to another incident",
            "detail": "d",
            "confidence": 0.5,
            "hash": "a" * 64,
            "previous_hash": "GENESIS",
            "created_at": "now",
        }
    )
    report = pm.generate(db, "inc-001", run_id)
    report["evidence"].append(
        {
            "text": "borrowed claim",
            "evidence_ids": [str(foreign["id"])],
            "state": pm.ENTAILMENT_UNCHECKED,
            "detail": "",
        }
    )

    problems = pm.verify(report, db, "inc-001")

    assert any(str(foreign["id"]) in item for item in problems)


def test_recorded_decisions_are_exempt_from_citation_but_labelled(tmp_path: Path):
    """An abstention is a decision, not a claim about evidence — and it says so."""

    db, run_id = _completed_incident(tmp_path)

    report = pm.generate(db, "inc-001", run_id)

    for section in ("ruled_out", "actions", "open_items"):
        for entry in report[section]:
            assert entry["state"] == pm.CITED
            assert entry["detail"], f"{section} entry without an explanation"


def test_abstention_and_gate_refusals_appear_as_ruled_out(tmp_path: Path):
    db, run_id = _completed_incident(tmp_path)

    report = pm.generate(db, "inc-001", run_id)

    texts = " ".join(entry["text"] for entry in report["ruled_out"])
    # The demo incident has no eligible memory, so the gate must have abstained and said why.
    assert "abstained" in texts
    assert "no_eligible_fact" in texts


def test_the_diagnosis_is_quoted_but_marked_unchecked(tmp_path: Path):
    """The model's account travels with the report and is explicitly not verified by it."""

    db, run_id = _completed_incident(tmp_path)

    markdown = pm.render_markdown(pm.generate(db, "inc-001", run_id))

    assert "What the system concluded" in markdown
    assert "not checked against the evidence above" in markdown or "not** checked" in markdown


def test_generation_makes_no_model_call(tmp_path: Path, monkeypatch):
    """A generator that re-asks a model can produce a narrative the record no longer supports."""

    def explode(*args, **kwargs):
        raise AssertionError("postmortem generation must not call a model")

    monkeypatch.setattr("httpx.Client", explode)
    monkeypatch.setattr("httpx.post", explode)

    db, run_id = _completed_incident(tmp_path)
    report = pm.generate(db, "inc-001", run_id)

    assert report["stats"]["evidence_rows"] > 0


def test_a_broken_chain_is_surfaced_in_the_open_items(tmp_path: Path):
    """If the chain fails, every citation above it is unverified and the report must say so."""

    db, run_id = _completed_incident(tmp_path)
    with db.connect() as conn:
        conn.execute(
            "UPDATE evidence SET hash = ? WHERE incident_id = ? AND id = "
            "(SELECT MIN(id) FROM evidence WHERE incident_id = ?)",
            ("0" * 64, "inc-001", "inc-001"),
        )

    report = pm.generate(db, "inc-001", run_id)

    assert report["chain"]["valid"] is False
    assert any("failed verification" in entry["text"] for entry in report["open_items"])


def test_markdown_carries_the_verification_states(tmp_path: Path):
    """The caveat belongs next to the text, not in a document nobody opens."""

    db, run_id = _completed_incident(tmp_path)
    markdown = pm.render_markdown(pm.generate(db, "inc-001", run_id))

    assert "no model call" in markdown
    assert "that it supports the sentence is not" in markdown


def test_unknown_incident_raises(tmp_path: Path):
    db, _ = _completed_incident(tmp_path)

    with pytest.raises(KeyError):
        pm.generate(db, "inc-nope")


def test_report_is_json_serialisable(tmp_path: Path):
    """It is served over HTTP, so nothing in it may be a set or a datetime."""

    db, run_id = _completed_incident(tmp_path)

    report = pm.generate(db, "inc-001", run_id)

    json.dumps(report)  # raises if a non-serialisable value slipped in
