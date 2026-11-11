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
```

`/api/health` reports the posture — `dispatch`, `auth_required`, `rate_limit_enabled`,
`memory_in_diagnosis` — because a hardened deployment and an open one look identical from the
outside until somebody checks.

## Why two services from one image

The API and the worker run the same code and differ only in command. A worker that drifts
from the API — different dependencies, different code, a migration applied in one place — is
a class of bug nobody wants to debug.

`SIGNALDESK_DISPATCH=queue` on the API is what makes the split real. Left at the default
`thread`, the API executes inline and the worker sits idle while everything still looks
healthy. That is the exact mistake `experiments/deploy/two_process_drill.py` exists to catch,
and `tests/test_deploy_drill.py` keeps it caught.

## Postgres, and a bug that only appeared in containers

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

- **One worker.** The drill proves the split works; it does not prove two workers scale. That
  question is blocked on the process-lock finding in `docs/architecture.md`.
- **No reverse proxy, no TLS.** `X-Forwarded-For` is ignored unless
  `SIGNALDESK_TRUST_FORWARDED_FOR=1`, which is only correct behind a proxy that overwrites it.
  Nothing in this repo terminates TLS.
- **No rate-limit sharing between processes.** Each worker process has its own buckets, so the
  effective limit is roughly N times the configured value.
- **No backup or migration story** for the Postgres volume beyond `pgdata`.
