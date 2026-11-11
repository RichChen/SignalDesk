"""Executing approved actions: the last mile of the closed loop.

Until now the product stopped at "a human approved an intent". That is a defensible place to
stop, but it means the evidence chain feeds a recommendation nobody acts on, and the
``policy_decisions`` outcome records an approval rather than a result.

This module closes that gap with four rules, each of which has a test:

1. **A fixed allowlist.** Only action kinds the system knows how to describe, verify and undo
   are executable. An unknown kind is refused with a reason, not attempted optimistically.
2. **Two humans for a high-risk action.** Approvals are recorded per approver, not as a single
   status field, so "two distinct people" is checkable rather than assumed. One person clicking
   twice is one approval.
3. **Execution happens at most once.** The execution row is claimed before the action runs; a
   retry returns the recorded result instead of acting twice.
4. **Every execution records before and after, plus how to undo it.** An action that cannot
   state its own rollback is not allowed to run.

The default executor is **simulated**: it records what it would have changed and mutates
nothing. ``SIGNALDESK_ACTION_EXECUTION=off`` preserves the old behaviour exactly. There is no
executor here that touches real infrastructure, and adding one is a deliberate, separately
gated decision — the honest description is "the loop is closed against a sandbox, not against
production".
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from .db import Database, utc_now

# Kinds the system understands. A kind not listed here is not executable — the allowlist is the
# first line of defence, because "the model suggested it" is not a reason to run it.
KIND_SPECS: dict[str, dict[str, Any]] = {
    "pause_rollout": {
        "risk": "high",
        "approvals_required": 2,
        "summary": "Halt a rollout so no further instances pick up the new version.",
        "rollback": "Resume the rollout at the paused percentage.",
    },
    "schedule_followup": {
        "risk": "low",
        "approvals_required": 1,
        "summary": "Create a follow-up check instead of changing production state.",
        "rollback": "Cancel the scheduled check.",
    },
    "quarantine_session": {
        "risk": "high",
        "approvals_required": 2,
        "summary": "Detach an agent session from its tools without deleting its trace.",
        "rollback": "Reattach the session with the same tool policy.",
    },
    "raise_log_level": {
        "risk": "low",
        "approvals_required": 1,
        "summary": "Increase logging on one service for a bounded window.",
        "rollback": "Restore the previous level at the end of the window.",
    },
}


class ActionRefused(Exception):
    """The action is not executable, and the message says why."""


@dataclass(frozen=True)
class ExecutionResult:
    ok: bool
    before: dict[str, Any]
    after: dict[str, Any]
    detail: str = ""
    rollback: dict[str, Any] = field(default_factory=dict)


class Executor(Protocol):
    name: str

    def execute(self, action: dict[str, Any], spec: dict[str, Any]) -> ExecutionResult: ...

    def rollback(self, execution: dict[str, Any]) -> ExecutionResult: ...


class SimulatedExecutor:
    """Records what would have changed; mutates nothing.

    Deliberately boring. A deterministic before/after keeps the audit record meaningful and
    testable without giving this repository the ability to alter real infrastructure.
    """

    name = "simulated"

    def execute(self, action: dict[str, Any], spec: dict[str, Any]) -> ExecutionResult:
        target = str(action.get("description") or action.get("label") or "")
        return ExecutionResult(
            ok=True,
            before={"state": "unchanged", "target": target},
            after={"state": "simulated", "target": target, "effect": spec.get("summary", "")},
            detail="simulated: intent recorded, no infrastructure was contacted",
            rollback={"plan": spec.get("rollback", ""), "applied": False},
        )

    def rollback(self, execution: dict[str, Any]) -> ExecutionResult:
        return ExecutionResult(
            ok=True,
            before={"state": "simulated"},
            after={"state": "rolled_back"},
            detail="simulated: rollback recorded, no infrastructure was contacted",
        )


def spec_for(kind: str) -> dict[str, Any]:
    spec = KIND_SPECS.get(kind)
    if spec is None:
        raise ActionRefused(
            f"action kind {kind!r} is not executable. Known kinds: "
            + ", ".join(sorted(KIND_SPECS))
        )
    return spec


def record_approval(
    db: Database,
    *,
    action_id: str,
    approver: str,
    decision: str = "APPROVED",
) -> dict[str, Any]:
    """Record one person's decision.

    Approvals are rows rather than a status field precisely so the two-person rule can be
    checked: ``approver`` must identify a person or credential, and the same one twice is one
    approval.
    """

    row = {
        "id": f"apr-{uuid.uuid4().hex[:10]}",
        "action_id": action_id,
        "approver": approver,
        "decision": decision,
        "created_at": utc_now(),
    }
    with db._lock, db.connect() as conn:
        conn.execute(
            """INSERT INTO action_approvals (id,action_id,approver,decision,created_at)
            VALUES (?,?,?,?,?)
            ON CONFLICT (action_id,approver) DO NOTHING""",
            (row["id"], action_id, approver, decision, row["created_at"]),
        )
    return row


def approvals_for(db: Database, action_id: str) -> list[dict[str, Any]]:
    with db._lock, db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM action_approvals WHERE action_id = ? ORDER BY created_at",
            (action_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def distinct_approvers(db: Database, action_id: str) -> list[str]:
    return [
        str(row["approver"])
        for row in approvals_for(db, action_id)
        if str(row["decision"]).upper() == "APPROVED"
    ]


def execute_action(
    db: Database,
    *,
    action_id: str,
    executor: Executor,
) -> dict[str, Any]:
    """Run an approved action at most once, recording before/after and the rollback plan."""

    action = db.get_action(action_id)
    if action is None:
        raise KeyError(action_id)

    spec = spec_for(str(action.get("kind") or ""))

    if str(action.get("status")).upper() not in {"APPROVED", "EXECUTING", "EXECUTED"}:
        raise ActionRefused(
            f"action is {action.get('status')}, not APPROVED; nothing may execute before a human decision"
        )

    approvers = distinct_approvers(db, action_id)
    required = int(spec["approvals_required"])
    if len(approvers) < required:
        missing = required - len(approvers)
        raise ActionRefused(
            f"needs {missing} more approval(s): action kind {action['kind']!r} requires "
            f"{required} distinct approver(s), {len(approvers)} recorded "
            f"({', '.join(approvers) or 'none'})"
        )

    existing = get_execution(db, action_id)
    if existing is not None:
        # At most once: a retry is a replay, not a second side effect.
        return {**existing, "replayed": True}

    if not _claim_execution(db, action_id=action_id, executor=executor.name):
        raise ActionRefused("execution was claimed by another request")

    try:
        result = executor.execute(action, spec)
    except Exception as exc:
        _finish_execution(
            db,
            action_id=action_id,
            state="FAILED",
            result={
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "rollback": {"plan": spec.get("rollback", ""), "applied": False},
            },
        )
        db.update_action_status(action_id, "FAILED")
        raise

    _finish_execution(
        db,
        action_id=action_id,
        state="EXECUTED",
        result={
            "ok": result.ok,
            "before": result.before,
            "after": result.after,
            "detail": result.detail,
            "rollback": result.rollback,
        },
    )
    db.update_action_status(action_id, "EXECUTED")
    execution = get_execution(db, action_id)
    assert execution is not None
    return execution


def rollback_action(db: Database, *, action_id: str, executor: Executor) -> dict[str, Any]:
    """Undo an executed action, once, and record it.

    A rollback of something that never ran would create a false audit trail, so it is refused
    rather than treated as a no-op.
    """

    execution = get_execution(db, action_id)
    if execution is None:
        raise ActionRefused("nothing to roll back: this action was never executed")
    if execution["state"] == "ROLLED_BACK" or execution["rolled_back_at"]:
        # A replay of a rollback is a replay, not a second undo.
        return {**execution, "replayed": True}
    if execution["state"] != "EXECUTED":
        raise ActionRefused(
            f"only an executed action can be rolled back; this one is {execution['state']}"
        )

    result = executor.rollback(execution)
    payload = dict(execution.get("result") or {})
    payload["rollback"] = {**result.rollback, "applied": True, "detail": result.detail}
    with db._lock, db.connect() as conn:
        conn.execute(
            """UPDATE action_executions
            SET state = 'ROLLED_BACK', rolled_back_at = ?, result_json = ?
            WHERE action_id = ? AND state = 'EXECUTED'""",
            (utc_now(), json.dumps(payload, ensure_ascii=False, sort_keys=True), action_id),
        )
    db.update_action_status(action_id, "ROLLED_BACK")
    rolled = get_execution(db, action_id)
    assert rolled is not None
    return rolled


def get_execution(db: Database, action_id: str) -> dict[str, Any] | None:
    with db._lock, db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM action_executions WHERE action_id = ?", (action_id,)
        ).fetchone()
    if row is None:
        return None
    record = dict(row)
    record["result"] = json.loads(record.pop("result_json") or "{}")
    return record


def _claim_execution(db: Database, *, action_id: str, executor: str) -> bool:
    """Insert the execution row before running, so a concurrent retry cannot also run."""

    now = utc_now()
    with db._lock, db.connect() as conn:
        cursor = conn.execute(
            """INSERT INTO action_executions
            (action_id,state,executor,started_at,result_json)
            VALUES (?,?,?,?,?)
            ON CONFLICT (action_id) DO NOTHING""",
            (action_id, "EXECUTING", executor, now, "{}"),
        )
        return cursor.rowcount == 1


def _finish_execution(
    db: Database, *, action_id: str, state: str, result: dict[str, Any]
) -> None:
    with db._lock, db.connect() as conn:
        conn.execute(
            """UPDATE action_executions SET state = ?, finished_at = ?, result_json = ?
            WHERE action_id = ?""",
            (state, utc_now(), json.dumps(result, ensure_ascii=False, sort_keys=True), action_id),
        )


def executability(db: Database, action: dict[str, Any]) -> dict[str, Any]:
    """Explain, without acting, whether this action could execute and what is missing.

    The dashboard uses this so an operator sees "needs one more approval" instead of
    discovering it by clicking.
    """

    kind = str(action.get("kind") or "")
    try:
        spec = spec_for(kind)
    except ActionRefused as exc:
        return {"executable": False, "reason": str(exc), "approvals": 0, "required": None}

    approvers = distinct_approvers(db, str(action["id"]))
    required = int(spec["approvals_required"])
    execution = get_execution(db, str(action["id"]))
    return {
        "executable": (
            str(action.get("status")).upper() in {"APPROVED", "EXECUTED", "ROLLED_BACK"}
            and len(approvers) >= required
        ),
        "reason": "" if len(approvers) >= required else f"needs {required - len(approvers)} more approval(s)",
        "approvals": len(approvers),
        "required": required,
        "approvers": approvers,
        "risk": spec["risk"],
        "rollback": spec["rollback"],
        "execution": execution,
    }
