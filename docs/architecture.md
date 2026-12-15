# SignalDesk architecture notes

## Workflow contract

Every investigation has a durable run record and moves through five explicit steps:

1. **Triage** normalizes the alert and records severity/scope.
2. **Telemetry** asks read-only adapters for metrics, logs, health, and deploy observations.
3. **Runbook** retrieves the closest operational procedure using service and symptom terms.
4. **Synthesis** states a diagnosis with a confidence score and links it to evidence.
5. **Policy gate** turns any mutation into a pending action that requires a human decision.

The demo worker emits timeline events as it progresses. The dashboard can consume the same stream over SSE, while the SQLite store makes a run replayable after a process restart.

## Evidence model

Each evidence record stores a claim, the underlying detail, source, confidence,
connector provenance, and a SHA-256 hash that includes the previous record hash.
This makes accidental edits detectable and gives the UI a simple integrity
check to display. The connector contract is read-only by design, while the
review API projects citation and memory decisions without mutating evidence.
This is not a replacement for a signed audit log; the next production step is
to move the chain head into a tamper-evident append-only store.

## Production seams

- Replace `Database` with Postgres repositories while keeping the domain methods.
- Replace `DemoTelemetry` with Prometheus/Loki/GitHub adapters implementing the same observation contract.
- Replace lexical retrieval with an embedding index, retaining the runbook ID and score in evidence.
- Add API-key tenant context before exposing the webhook publicly.
- Run the worker behind a queue and add a lease/idempotency key for duplicate alerts.

## AgentOps extension

Agent traces enter through the same incident store. A deterministic detector currently identifies four high-value failure shapes: prompt injection, repeated failing tool loops, policy-denied operations, and cost/latency budget spikes. Each finding becomes evidence and a pending action, so the approval boundary is shared with service incidents.

The trace schema is intentionally small enough to adapt from JSONL or OpenTelemetry. A future collector can preserve the original provider trace ID, event hashes, tool policy version, and model version without changing the incident UI.


## Idempotency and the one-active-run rule (G-25)

Duplicate delivery is the normal case: webhooks retry, operators double-click, a proxy
replays after a timeout. Before this change every repeat opened another incident with its
own evidence chain and its own approval request, so one alert could be presented as two
events.

**Creating endpoints** take an `Idempotency-Key` header:

```powershell
curl -X POST localhost:8000/api/incidents -H "Idempotency-Key: alert-7741" `
  -H "Content-Type: application/json" -d '{...}'
```

| Situation | Result |
|---|---|
| Same key, same body, first time | work runs, response stored |
| Same key, same body, again | stored response replayed, nothing written |
| Same key, **different** body | `409`, because reusing a key for new content is a caller bug |
| Same key, first attempt still running | `409` with the timestamp of the claim |
| Same key, claim lease expired | the claim is taken over and the work runs |

The claim is one `INSERT ... ON CONFLICT (key) DO NOTHING`, so the winner is decided by the
database. **Without the header nothing is deduplicated** — two identical alerts at
different times are legitimately two incidents — and the response carries
`X-Idempotency-Hint` saying so.

**Investigating** does not use a key, because re-running an investigation after one
finishes is a legitimate operator action. What it needs is a mutex: at most one `QUEUED`
or `RUNNING` run per incident. That is a partial unique index plus a conditional insert,
so the database arbitrates instead of a check-then-insert that two workers can interleave.
A second concurrent request gets `409` with the id of the run already in flight.

### Verification, and what it cost

`tests/test_postgres_concurrency.py` races eight connections for one key against real
Postgres and asserts the guarded action ran exactly once. The suite originally took about
two minutes because every statement opened a new connection. The Postgres pool now reduces
that setup cost, and the measured result is recorded below.

`tests/test_postgres_queue_concurrency.py` applies the same multi-client check to the durable
run queue. It verifies one claim winner and that an expired worker lease cannot complete a
newer claim with the old fencing token.

### Connection pooling (added after measuring)

`Database.connect()` opened a connection per statement. Correct, but the Postgres
concurrency suite spent **121 seconds** on a handful of threads, almost all of it in TCP
setup. `app/db_pool.py` pools Postgres connections (SQLite stays unpooled: a local file
handle gains nothing from a pool and loses per-connection pragmas and thread affinity).

Measured on the same suite:

| | Wall time |
|---|---:|
| one connection per statement | 121.25s |
| pooled (max 8) | **16.65s** |

Pool rules that matter:

- an exception while a connection is in use **discards** it, because a connection in an
  unknown transaction state is a bug factory;
- a failed `connect()` gives its slot back, so one refused connection cannot wedge the pool;
- exhaustion raises `PoolExhausted` after a timeout rather than silently opening more.

**One change I reverted, and why it is recorded here.** Removing the process-wide
`RLock` for Postgres looked obviously right — Postgres takes its correctness from indexes
and single-statement upserts, so the lock only serialises — and it made the micro-benchmark
**worse**: 16.65s → 44.61s, because the threads then contended inside the server instead of
queueing in the process. Eight threads issuing `SELECT 1` measures contention, not
throughput, and a worker loop spends its time waiting on model calls. So the lock stays,
`NullLock` is kept in `app/db_pool.py` for whoever benchmarks real work, and the question
is open rather than decided.

## Durable run queue and crash recovery (G-26)

Investigations used to start as a daemon thread inside the API process. That is fine for a
single process and loses the work on restart: a run mid-flight stays `RUNNING` with nobody
to finish it, and the one-active-run guard (G-25) then blocks every later investigation of
that incident — a single crash could wedge an incident permanently.

A run is now written to `runs` **and** `run_queue` before any execution is attempted, so a
crash between the request and the first step leaves claimable work rather than a lost
request.

| Concern | Mechanism |
|---|---|
| Two workers, one run | claim is a compare-and-swap on `state='pending'`; the loser moves to the next candidate |
| Lease handoff | each claim has a random fencing token; renewal and terminal queue writes require the current worker id and token, and the worker heartbeats while the engine runs |
| Stale engine work | queue workers pass the token into `InvestigationEngine`; timeline, evidence, run, incident, and action writes stop when the token is no longer current |
| Worker dies mid-run | the queue row carries a lease; once it expires, `recover_stale` requeues the row **and** resets the run from `RUNNING` to `QUEUED` |
| Poison run | every claim increments `attempts`; past the budget the row goes `dead` and the run is marked `FAILED`, which frees the incident |
| Observability | `GET /api/queue` returns counts by state plus `stale_leases` |

The CAS is used instead of `FOR UPDATE SKIP LOCKED`: the latter is Postgres-only and would
need a second code path for SQLite. Under heavy contention the CAS retries more, which is
acceptable for a handful of workers and is noted rather than hidden.

**Verified across processes, not just in unit tests.** A run was queued, a second process
claimed it with an expired lease and abandoned it (leaving `processing: 1`, run `RUNNING` —
exactly what `kill -9` leaves behind), then a third process ran `python -m app.worker --once
--recover`, which logged `requeued 1 stale run(s)` and finished it: `AWAITING_APPROVAL`, 6
evidence rows, hash chain intact.

Run it with:

```powershell
# one job then exit — for cron, or a container one-shot
.venv-lg\Scripts\python.exe -m app.worker --once --recover

# loop until stopped
.venv-lg\Scripts\python.exe -m app.worker --name worker-1 --lease 120
```

`dispatch="thread"` remains the default for the demo and the tests, so nothing changes for
a single-process run. A multi-process deployment sets the API engine to `dispatch="queue"`
and runs workers separately.

## Two-process deployment (G-29)

Every component was tested alone — dialect, idempotency, queue, pool, auth, rate limiting —
and none of them had been run together. Assembly is where wiring mistakes live, so there is a
drill and it runs in the suite.

```powershell
# API: writes the run, returns immediately
$env:SIGNALDESK_DISPATCH = "queue"
.venv-lg\Scripts\python.exe -m uvicorn app.main:app --port 8000

# Worker: claims and executes, in another process
.venv-lg\Scripts\python.exe -m app.worker --name worker-1 --recover
```

`SIGNALDESK_DISPATCH=queue` is what makes the split real. With `thread` (the default) the API
walks the FSM in its own thread, so a separate worker would find nothing to claim and an API
restart would lose the run.

### What the drill asserts

| Step | Assertion | Why it matters |
|---|---|---|
| after `POST /investigate` | run is `QUEUED`, **0 evidence, no diagnosis** | proves the API did not execute inline — the one property a separate worker depends on |
| queue depth | `pending == 1` | the run is durable, not just in memory |
| after `worker --once` | `AWAITING_APPROVAL`, diagnosis present, ≥5 evidence rows | the other process did the work |
| `GET /evidence/verify` | `valid == true` | the chain written by the worker is checkable by the API |
| `POST /approve` | action becomes `APPROVED` | approval still needs a human and is recorded by the API |

Measured run: `dispatch=queue`, 1 incident, 1 run, worker process claimed `run-fede7b7490`,
finished with 5 evidence rows, chain valid, queue `done: 1`.

### The drill is tested for being able to fail

A drill that cannot fail is decoration. `drill_negative_check.py` forces
`SIGNALDESK_DISPATCH=thread` and neutralises the health-based check, so only the
post-`investigate` assertions remain. The drill then fails with
`status: RUNNING, current_step: triage` — the API executing inline. Both guard rails are
therefore live, not assumed.

```powershell
$env:SIGNALDESK_TEST_DEPLOY_DRILL = "1"
.venv-lg\Scripts\python.exe -m pytest -q tests\test_deploy_drill.py
```

Skipped by default because it spawns two processes and takes ~13s.

### What this still does not cover

- **One worker only.** The drill proves the split works; it does not prove two workers scale.
  That question is open because of the process lock finding recorded above.
- **No container, no proxy.** There is no Dockerfile and no reverse proxy in front, so TLS,
  `X-Forwarded-For` handling, and graceful shutdown on SIGTERM are all untested.
- **Worker supervision.** `--recover` must be run by something (cron, a supervisor, or the
  container entrypoint). Nothing in the repo schedules it.
