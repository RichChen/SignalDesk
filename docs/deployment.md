# Deployment

Three services, and the shape is the point: **the API never executes an investigation.**

```
postgres   durable state, shared by both application services
api        accepts requests, writes run + queue rows, returns immediately
worker     claims runs and executes them, and recovers a crashed peer's leases
```

## Quick start

```powershell
copy .env.example .env          # then set POSTGRES_PASSWORD
docker compose up -d --build
curl http://localhost:8000/api/health
curl http://localhost:8000/api/ready
```

`/api/health` reports the posture — `dispatch`, `auth_required`, `rate_limit_enabled`,
`memory_in_diagnosis` — because a hardened deployment and an open one look identical from the
outside until somebody checks.

The API and worker validate their execution settings before opening the database. Unknown
dispatch/workflow/action modes, non-positive limits, out-of-range abstention floors, and
enabled connectors without the required URL or repository refs fail at startup instead of
silently selecting a different path.

Demo incidents and runbooks are seeded automatically only for the local SQLite/thread path.
Queue or Postgres deployments leave the database untouched unless `SIGNALDESK_SEED_DEMO=1` is
set explicitly. Compose defaults this setting to `0` to keep real stores free of demo data.

## Why two services from one image

The API and the worker run the same code and differ only in command. A worker that drifts
from the API — different dependencies, different code, a migration applied in one place — is
a class of bug nobody wants to debug.

`SIGNALDESK_DISPATCH=queue` on the API is what makes the split real. Left at the default
`thread`, the API executes inline and the worker sits idle while everything still looks
healthy. That is the exact mistake `experiments/deploy/two_process_drill.py` exists to catch,
and `tests/test_deploy_drill.py` keeps it caught.

## Postgres, and a bug that only appeared in containers

`/api/ready` is the deployment readiness probe. It performs a real `SELECT 1` against the
configured store and returns `503` when the database cannot be reached. Both probes are
anonymous and exempt from rate limiting so an orchestrator can use them before credentials
or tenant context exist. `/api/health` remains liveness only and can still return `200` while
the database is unavailable.

`SIGNALDESK_DB_PATH` accepts a file path (SQLite) or a `postgresql://` URL. The dialect is
chosen from the value itself.

That went wrong in a way worth recording, because it was silent:

1. `settings.db_path` was typed `Path`, and `Path("postgresql://h/db")` normalises to
   `postgresql:/h/db` (on Windows it also flips the separators). The dialect check no longer
   recognised the URL and **fell back to SQLite**.
2. In compose, that produced **two private SQLite databases** — one inside the API container,
   one inside the worker. The API queued work the worker could never see, while both health
   checks reported success.

Two fixes, both now tested (`tests/test_dsn_resolution.py`):

- `settings.db_path` is a `str`, so nothing normalises the URL;
- `dialect_for` **raises** on anything that looks like a DSN but is malformed, instead of
  quietly treating it as a filename. Failing at startup is the only safe behaviour; a silent
  fallback splits a deployment's own database in two.

## Concurrent startup, and a second silent bug

`CREATE TABLE IF NOT EXISTS` is not safe under concurrency in Postgres. Two sessions can both
observe "absent", both attempt the creation, and one fails with
`duplicate key value violates unique constraint "pg_type_typname_nsp_index"`. The same applies
to `ALTER TABLE ... ADD COLUMN` in the migration block.

The API and worker containers start together, so the worker crashed on boot and only came up
on its restart policy. The fix has two parts:

1. `init_schema` holds a **session-level advisory lock** (`pg_advisory_lock`) across the whole
   block, so one process creates or migrates the schema at a time.
2. The transaction is **committed before the lock is released**. Releasing first let the next
   process acquire the lock while the DDL was still uncommitted — it could not see the new
   tables, tried to create them, and lost the race the moment the commit landed. A lock that
   is handed over before the work is visible protects nothing.

`tests/test_schema_concurrency.py` starts six real processes against a real server and
requires all of them to succeed.

## Graceful shutdown

`docker stop` sends SIGTERM and then SIGKILL after the grace period. The worker used to ignore
it: the loop never checked the stop event, so every stop waited out the full grace period and
died the hard way. It now checks between iterations and sleeps in short slices, so a stop
takes well under a second when idle. Measured: **0.7s**, with `signal 15 received` followed by
`worker stopped` in the log.

The API has no background execution to drain; `stop_grace_period: 20s` is generous headroom,
not a requirement.

## Worker supervision, without an external scheduler

A crashed worker leaves a queue row in `processing` with a lease that will expire. Something
has to requeue it, and previously **nothing did** — `--recover` existed but no scheduler ran
it, so a crashed run stayed stuck forever and the one-active-run guard then blocked every
later investigation of that incident.

The worker now recovers on its own:

```
--recover-every 30   # seconds between automatic stale-lease recovery (0 disables)
```

Verified in containers: queue at `stale_leases: 1`, worker restarted, and within one recovery
interval it logged `requeued 1 stale run(s)` and finished the run — 5 evidence rows, hash
chain valid, no human action.

## What the image does not contain

`.dockerignore` is the cheapest place to stop a leak, and the previous image had three
problems worth naming:

| Problem | Now |
|---|---|
| `COPY data ./data` baked a developer's SQLite database — and every incident in it — into the image | `data/` is excluded; the container creates its own |
| `.env` was in the build context, so a real API key could enter a layer | `.env` and `.env.*` excluded, `!.env.example` kept |
| ran as root | `USER signaldsk`, uid 10001 |

`tests/test_packaging.py` asserts all three, plus that `.env.example` and `requirements.txt`
stay in sync with the code. Both files had already drifted: the template was missing eight
real settings, and `requirements.txt` had no Postgres driver at all.

## Operationally still open

### Recovering a pre-upgrade queued investigation

Older versions could commit a queued run before adding its queue entry. Identify
candidates by querying the deployment database:

```sql
SELECT r.id, r.incident_id, r.started_at
FROM runs r LEFT JOIN run_queue q ON q.run_id = r.id
WHERE r.status = 'QUEUED' AND q.run_id IS NULL;
```

A thread-dispatched run also briefly has this shape. Confirm the affected API
was in queue mode from deployment records, or stop the API process that could
still own the run before repair. For **one confirmed orphan**, replace the example
ID below with its run ID. This statement uses the existing run's incident and UTC
start timestamp, queues it only while it is still queued, and is safe to repeat:

```sql
INSERT INTO run_queue (run_id, incident_id, state, attempts, available_at, enqueued_at)
SELECT id, incident_id, 'pending', 0, started_at, started_at FROM runs
WHERE id = 'run-EXAMPLE' AND status = 'QUEUED'
ON CONFLICT (run_id) DO NOTHING;
```

The normal worker can now claim that investigation. New queue starts commit
the run, incident status and queue row together.

Older databases can also contain multiple action IDs for the same policy-gate
intent. List candidates for inspection:

```sql
SELECT incident_id, run_id, kind, COUNT(*) AS actions
FROM actions
WHERE run_id IS NOT NULL
GROUP BY incident_id, run_id, kind HAVING COUNT(*) > 1;
```

For a flagged run, check each action ID, its timeline, approvals, executions
and attempts. If all duplicates are pending and none has approvals or execution
history, reject all of them through the normal action API and start a fresh
investigation. Rejecting an action closes its run's decision, so the surviving
action must come from the new run. If any copy was approved or executed, hold
all further approvals and reconcile the recorded result with the operator
before deciding whether another intervention is needed. Preserve the original
rows for audit. New proposals use one stable primary key per run and policy
step; upgrading does not retroactively alter earlier decisions.

- **One worker.** The drill proves the split works; it does not prove two workers scale. That
  question is blocked on the process-lock finding in `docs/architecture.md`.
- **No reverse proxy, no TLS.** `X-Forwarded-For` is ignored unless
  `SIGNALDESK_TRUST_FORWARDED_FOR=1`, which is only correct behind a proxy that overwrites it.
  Nothing in this repo terminates TLS.
- **No rate-limit sharing between processes.** Each worker process has its own buckets, so the
  effective limit is roughly N times the configured value.
- **Backups and migrations are operator-run.** The repeatable migration/queue smoke and a
  temporary-database `pg_dump`/`pg_restore` drill are documented in
  [docs/postgres-operations.md](postgres-operations.md); Compose does not schedule backups.
