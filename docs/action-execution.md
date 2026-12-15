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
| `sandbox` | Runs the approved action against an isolated in-memory rehearsal. No connector or network call is available. |
| `canary` | Records a canary rehearsal with the same approval and fencing contract. It still cannot contact production. |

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
attempt is visible rather than looking like it never happened. A later call starts a new
attempt with a fresh idempotency key. Repeating the same explicit idempotency key replays that
attempt. `action_execution_attempts` keeps both the injected failure and the successful retry.

Queue workers can pass the action's `run_id`, `run_version`, worker id, and lease token. The
executor checks the current run version and queue lease before claiming an attempt. Every claim
also receives an execution token, and completion requires that token, so an expired worker
cannot finish a newer attempt after `recover_stale` requeues the run and increments its version.

## Every execution states its own undo

An execution records `before`, `after`, `detail`, and `rollback.plan`. If an action kind cannot
describe how to undo itself, it is not executable — that is why `rollback` is part of the spec
rather than an optional field.

`POST /api/actions/{id}/rollback` claims an executed action before calling the executor. A
second worker receives a 409 while the first rollback is in progress, and a repeated request
after completion replays the recorded result without adding another timeline event. A rollback
of anything that never ran is refused. A rollback record for a non-event would be a false audit
trail, which is worse than a missing one.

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

- **Nothing in production is touched.** `simulate`, `sandbox`, and `canary` are all in-memory,
  no-network rehearsal modes by construction. A real executor would still need an isolated
  sandbox, a separately scoped canary credential, and an operator able to observe the blast
  radius; this repository deliberately does not invent those external side effects.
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

## Approval expiry (G-32)

An approval is a statement about a moment. `SIGNALDESK_APPROVAL_TTL_SECONDS` (default 14400, four
hours) decides how long it counts.

- Approving again **refreshes** the window. The row is an upsert, not `DO NOTHING`: otherwise a
  person whose approval lapsed could never restore it, and the only workaround would be issuing a
  second credential — a worse outcome than a refresh.
- `TTL <= 0` **accepts nothing**. A zero window whose boundary still counted would let a
  misconfigured deployment execute actions it meant to forbid, and for this kind of mistake the
  safe direction is to refuse.
- An unparseable timestamp is treated as expired. A timestamp that cannot be read cannot be
  trusted to be fresh.
- A refusal names the approvers and the window:
  `needs 1 more approval(s) … 1 approval(s) outside the 0s window (local-operator)`.

`executability()` takes the same window as a parameter. A report computed with a different TTL
would happily say "ready" while the guard refuses, so the caller must pass the configured value.

## Reward feedback (G-32)

`policy_decisions.reward` used to be written as `1.0` on the approve path regardless of what
happened to the action. That made the policy record claim "this worked" about actions that failed,
were rolled back, or never ran.

Reward is now derived from **the human decision and the action's fate**, with the derivation
stored next to the number:

| decision | execution | reward | `reward_basis` |
|---|---|---:|---|
| rejected | — | 0.0 | `rejected` |
| expired | — | 0.0 | `expired` |
| approved | executed | 1.0 | `executed` |
| approved | rolled_back | 0.1 | `rolled_back` |
| approved | failed | 0.05 | `execution_failed` |
| approved | deferred | 0.0 | `pending_execution` (non-terminal) |
| approved | not_requested | 0.6 | `approval_only` |

Two entries are **provisional, and marked as such**: `approval_only` (execution disabled, so we
know a human approved and nothing about whether the action worked) and `pending_execution`
(waiting for a second approver). Do not use either as a training target without accounting for
that.

### Immutable closes, explicit revisions

`close_for_run` is idempotent: a terminal decision is **never rewritten** by it, so a duplicate
approve click cannot change a recorded reward. When the facts genuinely change — an executed
action is later rolled back — the rollback endpoint calls `revise_for_run` instead, which
overwrites deliberately and records `revision_reason` plus a `revisions` count.

Keeping these apart matters: collapsing them into "different number means new fact" would let any
repeated request rewrite history, which is exactly what the terminal marker exists to prevent. An
existing test (`test_close_for_run_is_terminal_and_idempotent`) asserted that and caught this.

A deferred approval closes **non-terminally**: the action's fate is unknown, so freezing a reward
there would record a number describing nothing. The `/execute` endpoint closes it terminally once
the second approver arrives.

### Verified live

| Scenario | Recorded |
|---|---|
| approve, execute, then roll back | `reward=0.1`, basis `rolled_back`, `revisions=1`, reason recorded |
| approve, execute | `reward=1.0`, basis `executed` |
| reject | `reward=0.0`, basis `rejected`, execution `not_requested` |
| approve with `TTL=0` | deferred: `1 approval(s) outside the 0s window`, `/execute` returns 409 |

### Still open

- **No expiry sweep.** Lapsed actions are refused at execution time but nothing marks the action
  itself as expired, so a queue view cannot show "5 approvals rotted". A scheduled sweep needs a
  scheduler that this repository still does not have for anything except the queue.
- **Reward is still not a learning signal.** It records a human decision and a simulated outcome;
  the values for `approval_only` and `pending_execution` are placeholders that say so. Training on
  them without filtering would teach the policy to predict the placeholder.

## Fault-injection and replay evidence

`tests/test_action_sandbox.py` is the small demonstration drill for this boundary. It proves
that a sandbox action is approval-gated and leaves the incident untouched, an injected sandbox
timeout records `FAILED` then retries as attempt 2 and replays idempotently, and an old run
version or expired queue lease is refused before an execution row is created. The focused suite
currently reports 3 passed sandbox/canary cases, alongside the existing action, API, queue and
recovery suites.
