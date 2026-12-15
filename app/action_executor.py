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
nothing. ``SIGNALDESK_ACTION_EXECUTION=off`` preserves the old behaviour exactly. The opt-in
``sandbox`` and ``canary`` executors are also in-memory rehearsals. There is no executor here
that touches real infrastructure, and adding one is a deliberate, separately gated decision.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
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


# An approval is a statement about a moment, not a permanent grant. Without a window, an
# action approved during one incident could be executed weeks later against a system whose
# state has moved on — which is exactly the class of mistake approvals exist to prevent.
APPROVAL_TTL_SECONDS = 4 * 60 * 60


@dataclass(frozen=True)
class ExecutionResult:
    ok: bool
    before: dict[str, Any]
    after: dict[str, Any]
    detail: str = ""
    rollback: dict[str, Any] = field(default_factory=dict)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    text = str(ts).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def approval_expiry(created_at: str, ttl_seconds: int = APPROVAL_TTL_SECONDS) -> str:
    """When this approval stops counting."""

    stamped = _parse(created_at) or _now_utc()
    return (stamped + timedelta(seconds=ttl_seconds)).isoformat().replace("+00:00", "Z")


def is_expired(created_at: str, *, ttl_seconds: int = APPROVAL_TTL_SECONDS, now: str | None = None) -> bool:
    """Whether an approval has fallen outside its window.

    ``ttl_seconds <= 0`` means **nothing counts**. A zero or negative window is a configuration
    that says "do not accept approvals", and the safe reading of that is to refuse rather than
    to treat the boundary as still valid — a setting that accidentally permits execution is
    worse than one that accidentally blocks it.
    """

    if ttl_seconds <= 0:
        return True
    stamped = _parse(created_at)
    if stamped is None:
        # An unparseable timestamp cannot be trusted as fresh.
        return True
    reference = _parse(now) or _now_utc()
    return reference > stamped + timedelta(seconds=ttl_seconds)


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
    stage = "simulate"

    def execute(self, action: dict[str, Any], spec: dict[str, Any]) -> ExecutionResult:
        target = str(action.get("description") or action.get("label") or "")
        return ExecutionResult(
            ok=True,
            before={"state": "unchanged", "target": target},
            after={"state": "simulated", "target": target, "effect": spec.get("summary", "")},
            detail=f"{self.stage}: intent recorded, no infrastructure was contacted",
            rollback={"plan": spec.get("rollback", ""), "applied": False},
        )

    def rollback(self, execution: dict[str, Any]) -> ExecutionResult:
        return ExecutionResult(
            ok=True,
            before={"state": "simulated"},
            after={"state": "rolled_back"},
            detail="simulated: rollback recorded, no infrastructure was contacted",
        )


class SandboxExecutor(SimulatedExecutor):
    """Run an approved action against an isolated in-memory sandbox.

    The sandbox intentionally has no connector or network access. It exists to exercise the
    same approval, fencing, retry and rollback records that a future connector would use.
    """

    name = "sandbox"
    stage = "sandbox"


class CanaryExecutor(SimulatedExecutor):
    """Record a canary rehearsal without contacting production infrastructure."""

    name = "canary"
    stage = "canary"


def executor_for_mode(mode: str) -> Executor:
    """Select an explicitly enabled rehearsal executor. None of these contacts production."""

    normalized = str(mode or "").strip().lower()
    if normalized in {"simulate", "simulated"}:
        return SimulatedExecutor()
    if normalized == "sandbox":
        return SandboxExecutor()
    if normalized == "canary":
        return CanaryExecutor()
    raise ActionRefused(f"action execution mode {mode!r} is disabled")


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
    ttl_seconds: int = APPROVAL_TTL_SECONDS,
) -> dict[str, Any]:
    """Record — or refresh — one person's decision.

    Approvals are rows rather than a status field precisely so the two-person rule can be
    checked: ``approver`` identifies a credential, and the same one twice is one approval.

    Re-approving **refreshes** the window instead of being ignored. That matters because an
    approval expires: if the insert were ``DO NOTHING``, a person whose approval lapsed could
    never restore it, and the only way out would be creating a second credential — which is a
    worse outcome than a refresh.
    """

    created_at = utc_now()
    row = {
        "id": f"apr-{uuid.uuid4().hex[:10]}",
        "action_id": action_id,
        "approver": approver,
        "decision": decision,
        "created_at": created_at,
    }
    with db._lock, db.connect() as conn:
        conn.execute(
            """INSERT INTO action_approvals (id,action_id,approver,decision,created_at)
            VALUES (?,?,?,?,?)
            ON CONFLICT (action_id,approver) DO UPDATE SET
                decision = EXCLUDED.decision,
                created_at = EXCLUDED.created_at""",
            (row["id"], action_id, approver, decision, created_at),
        )
    return {**row, "expires_at": approval_expiry(created_at, ttl_seconds)}


def approvals_for(db: Database, action_id: str) -> list[dict[str, Any]]:
    with db._lock, db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM action_approvals WHERE action_id = ? ORDER BY created_at",
            (action_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def distinct_approvers(
    db: Database,
    action_id: str,
    *,
    ttl_seconds: int | None = None,
    now: str | None = None,
) -> list[str]:
    """Approvers whose approval is still inside the window.

    ``ttl_seconds=None`` returns every recorded approval regardless of age, which is what the
    audit view wants; the execution guard always passes a window.
    """

    counted: list[str] = []
    for row in approvals_for(db, action_id):
        if str(row["decision"]).upper() != "APPROVED":
            continue
        if ttl_seconds is not None and is_expired(
            str(row["created_at"]), ttl_seconds=ttl_seconds, now=now
        ):
            continue
        if str(row["approver"]) not in counted:
            counted.append(str(row["approver"]))
    return counted


def execute_action(
    db: Database,
    *,
    action_id: str,
    executor: Executor,
    approval_ttl_seconds: int = APPROVAL_TTL_SECONDS,
    run_id: str | None = None,
    run_version: int | None = None,
    worker_id: str | None = None,
    lease_token: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Run an approved action with approval, stage and lease fencing.

    ``run_id``/``run_version`` and ``worker_id``/``lease_token`` are optional for the legacy
    HTTP path. Queue workers should pass them so an old run or expired lease cannot submit a
    new action after recovery. A failed attempt may be retried with a fresh idempotency key.
    """

    action = db.get_action(action_id)
    if action is None:
        raise KeyError(action_id)

    spec = spec_for(str(action.get("kind") or ""))

    if str(action.get("status")).upper() not in {"APPROVED", "EXECUTING", "EXECUTED", "FAILED"}:
        raise ActionRefused(
            f"action is {action.get('status')}, not APPROVED; nothing may execute before a human decision"
        )

    if (worker_id is None) != (lease_token is None):
        raise ActionRefused("worker_id and lease_token must be supplied together")
    expected_run_id = run_id or action.get("run_id")
    if run_id is not None and action.get("run_id") != run_id:
        raise ActionRefused("stale run: action belongs to a different run")
    if run_version is not None:
        current_run = db.get_run(str(expected_run_id)) if expected_run_id else None
        current_version = int((current_run or {}).get("version", 1))
        if current_run is None or current_version != int(run_version):
            raise ActionRefused(
                f"stale run version: expected {run_version}, current {current_version}"
            )
    if worker_id is not None and not db.queue_lease_matches(
        str(expected_run_id), str(worker_id), str(lease_token)
    ):
        raise ActionRefused("stale lease: action submission is fenced")

    approvers = distinct_approvers(db, action_id, ttl_seconds=approval_ttl_seconds)
    required = int(spec["approvals_required"])
    if len(approvers) < required:
        missing = required - len(approvers)
        stale = [
            str(row["approver"])
            for row in approvals_for(db, action_id)
            if str(row["decision"]).upper() == "APPROVED"
            and str(row["approver"]) not in approvers
        ]
        expired_note = (
            f"; {len(stale)} approval(s) outside the {approval_ttl_seconds}s window "
            f"({', '.join(stale)})" if stale else ""
        )
        raise ActionRefused(
            f"needs {missing} more approval(s): action kind {action['kind']!r} requires "
            f"{required} distinct approver(s), {len(approvers)} recorded "
            f"({', '.join(approvers) or 'none'}){expired_note}"
        )

    stage = str(getattr(executor, "stage", "simulate"))
    if stage not in {"simulate", "sandbox", "canary"}:
        raise ActionRefused(f"unknown execution stage {stage!r}")
    claim = _claim_execution(
        db,
        action=action,
        executor=executor.name,
        stage=stage,
        run_id=expected_run_id,
        run_version=run_version,
        lease_token=lease_token,
        idempotency_key=idempotency_key,
    )
    if claim["replayed"]:
        return {**claim["execution"], "replayed": True}
    token = str(claim["execution_token"])
    attempt = int(claim["attempt"])

    try:
        result = executor.execute(action, spec)
    except Exception as exc:
        finished = _finish_execution(
            db,
            action_id=action_id,
            attempt=attempt,
            execution_token=token,
            state="FAILED",
            result={
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "rollback": {"plan": spec.get("rollback", ""), "applied": False},
            },
        )
        if not finished:
            raise ActionRefused("stale execution token: failed result was discarded") from exc
        db.update_action_status(action_id, "FAILED")
        raise

    terminal_state = "EXECUTED" if result.ok else "FAILED"
    finished = _finish_execution(
        db,
        action_id=action_id,
        attempt=attempt,
        execution_token=token,
        state=terminal_state,
        result={
            "ok": result.ok,
            "before": result.before,
            "after": result.after,
            "detail": result.detail,
            "rollback": result.rollback,
            "stage": stage,
        },
    )
    if not finished:
        raise ActionRefused("stale execution token: completed result was discarded")
    db.update_action_status(action_id, terminal_state)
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
    if execution["state"] == "ROLLING_BACK":
        raise ActionRefused("rollback is already in progress")
    if execution["state"] != "EXECUTED":
        raise ActionRefused(
            f"only an executed action can be rolled back; this one is {execution['state']}"
        )

    # Claim the rollback before calling the executor. The executor is currently simulated,
    # but this boundary must still prevent two API workers from invoking a future connector
    # twice. A process that dies here leaves an explicit in-progress state for recovery rather
    # than silently permitting a second side effect.
    with db._lock, db.connect() as conn:
        claimed = conn.execute(
            "UPDATE action_executions SET state = 'ROLLING_BACK' WHERE action_id = ? AND state = 'EXECUTED'",
            (action_id,),
        )
    if claimed.rowcount != 1:
        latest = get_execution(db, action_id)
        if latest and latest.get("state") == "ROLLED_BACK":
            return {**latest, "replayed": True}
        raise ActionRefused("rollback is already in progress")

    try:
        result = executor.rollback(execution)
    except Exception:
        with db._lock, db.connect() as conn:
            conn.execute(
                "UPDATE action_executions SET state = 'EXECUTED' WHERE action_id = ? AND state = 'ROLLING_BACK'",
                (action_id,),
            )
        raise
    payload = dict(execution.get("result") or {})
    payload["rollback"] = {**result.rollback, "applied": True, "detail": result.detail}
    with db._lock, db.connect() as conn:
        finalized = conn.execute(
            """UPDATE action_executions
            SET state = 'ROLLED_BACK', rolled_back_at = ?, result_json = ?
            WHERE action_id = ? AND state = 'ROLLING_BACK'""",
            (utc_now(), json.dumps(payload, ensure_ascii=False, sort_keys=True), action_id),
        )
    if finalized.rowcount != 1:
        latest = get_execution(db, action_id)
        if latest and latest.get("state") == "ROLLED_BACK":
            return {**latest, "replayed": True}
        raise ActionRefused("rollback completion was fenced")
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


def _claim_execution(
    db: Database,
    *,
    action: dict[str, Any],
    executor: str,
    stage: str,
    run_id: str | None,
    run_version: int | None,
    lease_token: str | None,
    idempotency_key: str | None,
) -> dict[str, Any]:
    """Claim an attempt before running, fencing stale completions and allowing retries."""

    action_id = str(action["id"])
    now = utc_now()
    with db._lock, db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM action_executions WHERE action_id = ?", (action_id,)
        ).fetchone()
        existing = dict(row) if row else None
        if existing is not None:
            state = str(existing.get("state", "")).upper()
            if state in {"EXECUTING", "EXECUTED", "ROLLED_BACK"}:
                return {"replayed": True, "execution": get_execution(db, action_id)}
            if state == "FAILED" and idempotency_key is None:
                idempotency_key = f"retry-{uuid.uuid4().hex}"
            elif idempotency_key is None:
                idempotency_key = f"{action_id}:{stage}:{run_id or ''}:{run_version or ''}"
            if existing.get("idempotency_key") == idempotency_key:
                return {"replayed": True, "execution": get_execution(db, action_id)}
            attempt = int(existing.get("attempt") or 1) + 1
        else:
            attempt = 1
            idempotency_key = idempotency_key or f"{action_id}:{stage}:{run_id or ''}:{run_version or ''}"
        token = uuid.uuid4().hex
        if existing is None:
            conn.execute(
                """INSERT INTO action_executions
                (action_id,state,executor,started_at,result_json,attempt,execution_token,stage,run_id,run_version,lease_token,idempotency_key)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (action_id, "EXECUTING", executor, now, "{}", attempt, token, stage, run_id, run_version, lease_token, idempotency_key),
            )
        else:
            cursor = conn.execute(
                """UPDATE action_executions SET state='EXECUTING', executor=?, started_at=?, finished_at=NULL,
                result_json='{}', rolled_back_at=NULL, attempt=?, execution_token=?, stage=?, run_id=?,
                run_version=?, lease_token=?, idempotency_key=?
                WHERE action_id=? AND state='FAILED'""",
                (executor, now, attempt, token, stage, run_id, run_version, lease_token, idempotency_key, action_id),
            )
            if cursor.rowcount != 1:
                return {"replayed": True, "execution": get_execution(db, action_id)}
        conn.execute(
            """INSERT INTO action_execution_attempts
            (id,action_id,attempt,state,executor,stage,run_id,run_version,lease_token,idempotency_key,execution_token,started_at,result_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"ax-{uuid.uuid4().hex[:12]}", action_id, attempt, "EXECUTING", executor, stage, run_id, run_version, lease_token, idempotency_key, token, now, "{}"),
        )
        return {"replayed": False, "execution_token": token, "attempt": attempt}


def _finish_execution(
    db: Database, *, action_id: str, attempt: int, execution_token: str, state: str, result: dict[str, Any]
) -> bool:
    finished_at = utc_now()
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True)
    with db._lock, db.connect() as conn:
        cursor = conn.execute(
            """UPDATE action_executions SET state = ?, finished_at = ?, result_json = ?
            WHERE action_id = ? AND attempt = ? AND execution_token = ? AND state = 'EXECUTING'""",
            (state, finished_at, encoded, action_id, attempt, execution_token),
        )
        if cursor.rowcount != 1:
            return False
        conn.execute(
            """UPDATE action_execution_attempts SET state=?, finished_at=?, result_json=?
            WHERE action_id=? AND attempt=? AND execution_token=?""",
            (state, finished_at, encoded, action_id, attempt, execution_token),
        )
        return True


def terminal_reward(*, decision: str, execution: str | None) -> tuple[float, str]:
    """Derive the terminal reward from the decision **and** the action's fate.

    Returns ``(reward, basis)``. The basis is stored alongside the number so anyone using these
    rows for training can filter or recompute; a reward with no stated derivation is a number
    nobody can argue with or audit.

    The formula, and why each case differs:

    | decision | execution | reward | basis |
    |---|---|---:|---|
    | rejected | — | 0.0 | `rejected` |
    | expired | — | 0.0 | `expired` |
    | approved | executed | 1.0 | `executed` |
    | approved | rolled_back | 0.1 | `rolled_back` |
    | approved | failed | 0.05 | `execution_failed` |
    | approved | deferred | 0.0 | `pending_execution` (non-terminal) |
    | approved | not_requested | 0.6 | `approval_only` |

    Two of these are deliberately **provisional, not measured**: `approval_only` (execution
    disabled, so we know a human approved but nothing about whether the action worked) and
    `pending_execution` (waiting for a second approver). Both are marked in the basis field, and
    neither should be used as a training target without accounting for that.
    """

    if decision == "rejected":
        return 0.0, "rejected"
    if decision == "expired":
        return 0.0, "expired"
    mapping = {
        "executed": (1.0, "executed"),
        "rolled_back": (0.1, "rolled_back"),
        "failed": (0.05, "execution_failed"),
        "deferred": (0.0, "pending_execution"),
        "not_requested": (0.6, "approval_only"),
    }
    if execution is None:
        return 0.6, "approval_only"
    reward, basis = mapping.get(execution, (0.0, f"unknown_execution:{execution}"))
    return reward, basis


def execution_state_label(execution: dict[str, Any] | None) -> str:
    """Map an execution row to the vocabulary ``terminal_reward`` understands."""

    if execution is None:
        return "not_requested"
    state = str(execution.get("state") or "").upper()
    return {
        "EXECUTED": "executed",
        "ROLLED_BACK": "rolled_back",
        "FAILED": "failed",
        "EXECUTING": "deferred",
    }.get(state, "not_requested")


def executability(
    db: Database,
    action: dict[str, Any],
    *,
    ttl_seconds: int = APPROVAL_TTL_SECONDS,
) -> dict[str, Any]:
    """Explain, without acting, whether this action could execute and what is missing.

    The dashboard uses this so an operator sees "needs one more approval" instead of
    discovering it by clicking. ``ttl_seconds`` must match the deployment's configured window,
    otherwise the report can claim an action is ready while the execution guard refuses it.
    """

    kind = str(action.get("kind") or "")
    try:
        spec = spec_for(kind)
    except ActionRefused as exc:
        return {"executable": False, "reason": str(exc), "approvals": 0, "required": None}

    approvers = distinct_approvers(db, str(action["id"]), ttl_seconds=ttl_seconds)
    stale = [
        str(row["approver"])
        for row in approvals_for(db, str(action["id"]))
        if str(row["decision"]).upper() == "APPROVED" and str(row["approver"]) not in approvers
    ]
    required = int(spec["approvals_required"])
    execution = get_execution(db, str(action["id"]))
    if len(approvers) >= required:
        reason = ""
    elif stale:
        reason = (
            f"needs {required - len(approvers)} more approval(s); "
            f"{len(stale)} lapsed outside the {ttl_seconds}s window "
            f"({', '.join(stale)}) — re-approve to restore"
        )
    else:
        reason = f"needs {required - len(approvers)} more approval(s)"
    return {
        "executable": (
            str(action.get("status")).upper() in {"APPROVED", "EXECUTED", "ROLLED_BACK"}
            and len(approvers) >= required
        ),
        "reason": reason,
        "approvals": len(approvers),
        "required": required,
        "approvers": approvers,
        "expired_approvers": stale,
        "approval_ttl_seconds": ttl_seconds,
        "risk": spec["risk"],
        "rollback": spec["rollback"],
        "execution": execution,
    }
