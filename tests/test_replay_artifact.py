from __future__ import annotations

from pathlib import Path

from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.replay import build, verify


def test_replay_artifact_contains_persisted_run_and_verifies(tmp_path: Path):
    db = Database(tmp_path / "replay.db")
    seed_demo(db)
    db.create_run(
        {
            "id": "run-replay",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    InvestigationEngine(db, sleeper=lambda _: None).run("run-replay")

    artifact = build(db, run_id="run-replay")

    assert artifact["artifact_version"] == "replay.v1"
    assert artifact["run"]["id"] == "run-replay"
    assert artifact["incident"]["id"] == "inc-001"
    assert artifact["evidence"]
    assert artifact["policy_decisions"]
    assert all(item["state_hash_valid"] for item in artifact["policy_decisions"])
    assert artifact["verification"] == {"ok": True, "problems": []}


def test_replay_artifact_detects_payload_tampering(tmp_path: Path):
    db = Database(tmp_path / "replay-tamper.db")
    seed_demo(db)
    db.create_run(
        {
            "id": "run-replay-tamper",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    InvestigationEngine(db, sleeper=lambda _: None).run("run-replay-tamper")

    artifact = build(db, run_id="run-replay-tamper")
    artifact["run"]["diagnosis"] = "tampered"

    report = verify(artifact)
    assert report["ok"] is False
    assert "artifact_hash does not match the replay payload" in report["problems"]


def test_replay_survives_later_investigation_and_checks_its_chain_prefix(tmp_path: Path):
    db = Database(tmp_path / "two-runs.db")
    seed_demo(db)
    engine = InvestigationEngine(db, dispatch="queue", sleeper=lambda _: None)
    first = engine.start("inc-002")["id"]
    engine.run(first)
    before = build(db, run_id=first)
    assert before["incident_context_source"] == "run_creation"
    assert before["verification"]["ok"]

    db.update_incident("inc-002", summary="input for the next investigation")
    second = engine.start("inc-002")["id"]
    # A new, still-empty run has no evidence yet and its incident is INVESTIGATING.
    assert build(db, run_id=second)["evidence_chain"] == {"valid": True, "checked": 0, "head": "GENESIS"}
    assert build(db, run_id=first) == before
    engine.run(second)
    after = build(db, run_id=second)
    assert after["incident"]["summary"] == "input for the next investigation"
    assert all(action["run_id"] == second for action in after["actions"])
    assert after["evidence_chain"]["checked"] == len(before["evidence"]) + len(after["evidence"])
    assert build(db, run_id=first) == before

    # An action belonging to A can still change after B starts.
    action = before["actions"][0]["id"]
    db.decide_action(action, "REJECTED")
    revised = build(db, run_id=first)
    assert revised["actions"][0]["status"] == "REJECTED"
    assert revised["artifact_hash"] != before["artifact_hash"]
    assert build(db, run_id=second) == after

    db.execute("UPDATE evidence SET detail = ? WHERE id = ?", ("changed", after["evidence"][0]["id"]))
    assert build(db, run_id=first) == revised
    assert build(db, run_id=second)["verification"]["ok"] is False
    db.execute("UPDATE evidence SET detail = ? WHERE id = ?", ("changed", before["evidence"][0]["id"]))
    assert build(db, run_id=first)["verification"]["ok"] is False
    assert build(db, run_id=second)["evidence_chain"]["broken_at"] == before["evidence"][0]["id"]


def test_legacy_replay_uses_only_context_recorded_by_the_run(tmp_path: Path):
    db = Database(tmp_path / "legacy.db")
    seed_demo(db)
    incident = db.get_incident("inc-002")
    # A database upgraded from the older schema has runs with no input snapshot.
    db.execute(
        "INSERT INTO runs (id,incident_id,status,current_step,started_at) VALUES (?,?,?,?,?)",
        ("old", "inc-002", "QUEUED", "queued", "2026-01-01T00:00:00Z"),
    )
    assert build(db, run_id="old")["incident"] == {"id": "inc-002"}
    InvestigationEngine(db, sleeper=lambda _: None).run("old")
    before = build(db, run_id="old")
    assert before["incident_context_source"] == "legacy_decision"
    assert before["incident"]["summary"] == incident["summary"]
    assert "status" not in before["incident"]
    db.update_incident("inc-002", summary="later", status="OPEN")
    assert build(db, run_id="old") == before

