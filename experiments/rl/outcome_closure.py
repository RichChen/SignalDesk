"""Deterministic replay for closing read-only observation decisions."""

from __future__ import annotations

import json
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.decision_log import ObservationDecisionLogger


def run(count: int = 200) -> dict[str, object]:
    # SQLite connections are intentionally short-lived in Database, but on
    # Windows the file can remain locked briefly after the final query. Keep
    # this replay file in the OS temp directory and avoid cleanup races.
    db = Database(Path(tempfile.gettempdir()) / f"signaldsk-closure-{uuid.uuid4().hex}.db")
    logger = ObservationDecisionLogger(db)
    for index in range(count):
        incident_id = f"closure-inc-{index:04d}"
        run_id = f"closure-run-{index:04d}"
        db.insert_incident({
                "id": incident_id,
                "title": "Synthetic closure replay",
                "service": "replay-service",
                "severity": "SEV3",
                "summary": "synthetic observation decision",
                "source": "replay",
                "payload": {},
        })
        db.create_run({
                "id": run_id,
                "incident_id": incident_id,
                "status": "RUNNING",
                "current_step": "telemetry",
                "started_at": "now",
        })
        decision = logger.record(
                incident_id=incident_id,
                run_id=run_id,
                state={"incident_id": incident_id, "step": "telemetry", "index": index},
                candidates=["telemetry.inspect", "runbook.search", "stop"],
                chosen_action="telemetry.inspect",
                observation_ids=[f"metrics-{index:04d}"],
                reward=0.1,
                done=False,
                outcome={"phase": "investigation", "terminal": False},
        )
        approved = index % 4 != 0
        logger.close_for_run(
                run_id,
                reward=1.0 if approved else 0.0,
                outcome={
                    "phase": "approval",
                    "human_decision": "approved" if approved else "rejected",
                    "root_cause": "synthetic-timeout" if approved else None,
                },
        )
        stored = db.get_policy_decision(decision["id"])
        assert stored and stored["done"] and stored["outcome"]["terminal"]
        logger.close_for_run(run_id, reward=0.0, outcome={"human_decision": "duplicate"})
        repeated = db.get_policy_decision(decision["id"])
        assert repeated and repeated["reward"] == (1.0 if approved else 0.0)
        assert repeated["outcome"]["human_decision"] in {"approved", "rejected"}

    decisions = db.list_policy_decisions()
    return {
        "trajectories": count,
        "terminal_rate": sum(item["done"] for item in decisions) / len(decisions),
        "terminal_outcome_rate": sum(item["outcome"].get("terminal") is True for item in decisions) / len(decisions),
        "duplicate_safe": all(item["outcome"].get("human_decision") in {"approved", "rejected"} for item in decisions),
        "approved_rate": sum(item["outcome"].get("human_decision") == "approved" for item in decisions) / len(decisions),
    }


if __name__ == "__main__":
    result = run()
    Path(__file__).with_name("OUTCOME_CLOSURE_RESULTS.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
