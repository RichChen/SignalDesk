# Executing approved actions (G-31)

The product used to stop at "a human approved an intent". Everything before that point is
evidence-first and auditable; everything after it was a sentence in a timeline. This document
covers what changed, what it deliberately does *not* do, and how each guarantee is tested.

## Enabling it

```powershell
$env:SIGNALDESK_ACTION_EXECUTION = "simulate"
```

| Mode | Behaviour |
|---|---|
| `off` (default) | Approving records the decision and writes a timeline entry. Nothing runs. |
| `simulate` | Runs the approved action against `SimulatedExecutor`: records a before/after snapshot and mutates nothing. |

There is **no `real` mode**, because no executor in this repository touches infrastructure.
Adding one is a separate, gated decision — not a configuration flag.

## The allowlist

An action is executable only if its `kind` is in `KIND_SPECS`:

| Kind | Risk | Approvals | Rollback |
|---|---|---:|---|
| `pause_rollout` | high | 2 | resume at the paused percentage |
| `schedule_followup` | low | 1 | cancel the scheduled check |
| `quarantine_session` | high | 2 | reattach with the same tool policy |
| `raise_log_level` | low | 1 | restore the previous level |

Anything else — including `unknown`, which is the default for a generated label — is refused
with a message listing the known kinds. "The model suggested it" is not a reason to run it.

`kind` is a new column on `actions`, defaulting to `unknown` for pre-existing rows. That default
is intentional: an action created before kinds existed should not silently become executable.

## Why approvals are rows

The two-person rule for a high-risk action is unenforceable against a single `status` field: one
person clicking twice looks identical to two people agreeing. Approvals are therefore rows keyed
by `(action_id, approver)`, and `approver` is the API key id — a credential identifies a person,
and the same credential twice is one approval.

```sql
UNIQUE (action_id, approver)
```

The endpoint records the approval *before* changing status, so an approval that arrives while
another is executing is still on record.

## Execution happens at most once

The execution row is inserted **before** the action runs, with `state = EXECUTING` and a primary
key on `action_id`. A concurrent or repeated request loses that insert and gets the recorded
result back with `replayed: true`. This is the same shape as the queue claim, for the same
reason: a read-then-write check can interleave, an insert cannot.

A failure records `state = FAILED` with the error and marks the action `FAILED`, so a failed
attempt is visible rather than looking like it never happened.

## Every execution states its own undo

An execution records `before`, `after`, `detail`, and `rollback.plan`. If an action kind cannot
describe how to undo itself, it is not executable — that is why `rollback` is part of the spec
rather than an optional field.

`POST /api/actions/{id}/rollback` undoes an executed action **once**, and is refused for
anything that never ran. A rollback record for a non-event would be a false audit trail, which
is worse than a missing one.

## Endpoints

| Method | Path | Notes |
|---|---|---|
| POST | `/api/actions/{id}/approve` | records the approval; executes when mode is `simulate` and the threshold is met |
| POST | `/api/actions/{id}/execute` | retry a deferred execution; idempotent |
| POST | `/api/actions/{id}/rollback` | undo once; 409 if nothing ran |
| POST | `/api/actions/{id}/reject` | records a rejection and never executes |

A deferred execution is not an error: approving a high-risk action with one signature returns
`execution: null` plus `deferred: "needs 1 more approval(s)…"`, so the operator sees what is
missing instead of a silent no-op.

`decide_action` and `update_action_status` are deliberately separate. Execution and rollback are
not human decisions, and overwriting `decided_at` with an execution time would destroy the audit
trail.

## What this closes, and what it does not

The loop is now: evidence → diagnosis → gated citation → approval → execution record →
`policy_decisions` outcome. What it closes is the **structural** gap: an approved intent produces
a recorded result with a before/after and an undo plan.

What it does **not** close:

- **Nothing in production is touched.** The executor is simulated by construction. A real
  executor needs a sandbox, a canary stage, credentials scoped to a single action, and an
  operator able to observe the blast radius — none of which exist here.
- **The policy decision still keys off the approval, not the outcome.** Feeding execution results
  back into `policy_decisions` as reward is the next step, and it needs real operator data this
  repository does not have.
- **The rollback is a record, not a compensating action.** A real rollback must itself be an
  approved, allowlisted action with its own audit trail.
- **No approval expiry.** An action approved today can be executed next month. Real approvals
  should expire.

## The usability cliff, stated plainly

With `SIGNALDESK_AUTH_REQUIRED=0` every request is `local-operator`, so **a high-risk action can
never gather its second approval** and therefore never executes. That is the rule working, not a
bug: one identity cannot satisfy a two-person requirement, and faking the second signature would
make the rule decorative.

The consequences, both intentional:

- The offline demo can only execute low-risk kinds (`schedule_followup`, `raise_log_level`).
  `notification-api` incidents produce `pause_rollout`, which will always defer — and say so.
- A deployment that wants high-risk execution must turn auth on and have two operators. That is
  the correct prerequisite order: identity first, side effects second.

`/api/health` reports `action_execution` alongside `auth_required`, so an operator can see the
combination rather than inferring it from a deferral message.
