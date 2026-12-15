# Continuous integration

CI is the remote enforcement layer for rules that otherwise depend on a
contributor remembering to run them. It does not decide whether a capability is
good enough; it only checks that the repository is internally consistent and
that the test suite still passes.

## What runs

`.github/workflows/ci.yml` runs on every push to any branch and on every pull
request. A concurrency group cancels an older run for the same branch when a
newer commit arrives.

| Job | Environment | Steps |
|---|---|---|
| `tests` | Ubuntu, Python 3.11 and 3.13 | `pip install -e ".[dev]"`, `python scripts/check_gates.py`, `pytest -q` |
| `frontend` | Ubuntu, Node 20 | `node --check frontend/app.js` |

No secrets are used, nothing is deployed, and no cache is configured. The jobs
need only the checked-out source.

## Why the gate check runs before pytest

`scripts/check_gates.py` is a separate step immediately before the test step.
The two checks answer different questions:

- The gate check reports **ledger drift**: a `passed` gate whose evidence file
  disappeared, a reproduction command pointing at a missing file, a module on
  the default path citing a non-`passed` gate, or an `app/*.py` module that is
  declared nowhere.
- `pytest` reports **behavioural regressions**. It also calls the gate checker
  through `tests/test_gates.py`, but that failure arrives among test output.

Keeping the ledger check first means a drift report is the first thing in the
job log, with one line per problem and the gate or module it belongs to. When
both run in the same `pytest` invocation, the signal is easy to bury in test
progress output.

## Running the same checks locally

The local runner mirrors the workflow order and works on Windows:

```powershell
.venv-lg\Scripts\python.exe scripts\ci_local.py
```

Or, with any Python on `PATH`:

```bash
python scripts/ci_local.py
```

It runs three steps in order:

1. `scripts/check_gates.py`
2. `pytest -q`
3. `node --check frontend/app.js`

By default the pytest step points `SIGNALDESK_DB_PATH` at a temporary SQLite
database, so old idempotency keys or background-demo rows cannot contaminate a
new local check. To intentionally test a persistent SQLite file or a Postgres
server, pass it explicitly:

```powershell
python scripts\ci_local.py --db data\ci-local.db
python scripts\ci_local.py --db postgresql://user:password@localhost:5432/signaldsk
```

Each step is labelled and the final summary lists `PASS`, `FAIL`, or `SKIP` per
step. The exit code is non-zero when any executed step fails. If Node is not on
`PATH`, the frontend check is marked `SKIP` with the reason and does not fail
the run. To skip it even when Node is installed:

```bash
python scripts/ci_local.py --skip-node
```

Skipping Node locally is useful on a machine without a frontend toolchain, but
the remote `frontend` job still runs the same syntax check.

## CI green, gate passed, and shippable are three different things

CI is the outermost check and the weakest claim:

1. **CI green** means the workflow steps ran successfully for that commit. It
   says nothing about whether a capability has evidence, and it does not flip
   any gate status. For example, G-21 (this CI wiring) is tracked in
   `GATES.md`; adding a workflow file is not what makes that gate `passed`.
2. **A gate is `passed`** when `GATES.md` says so and its evidence file and
   reproduction command still exist. That is a claim about one capability
   clearing its stated threshold. It does not mean every capability is ready,
   and it does not lift the repository's prohibitions.
3. **Shippable** is a separate release judgment. It includes the product path,
   unresolved `blocked` capabilities, security and human approvals, operational
   readiness, and anything a gate does not measure.

In short: CI green does not mean the gates passed, and gates passing does not
mean the product is shippable. Passing CI is a necessary housekeeping
condition, not a promotion decision.

## Who changes the ledger

Only experiment results may change a gate status. CI only detects drift between
what the ledger claims and what exists in the repository; it does not run the
experiments and cannot decide that a capability passed.

If CI fails because the ledger and the tree disagree, fix the disagreement by
restoring the evidence, correcting the reproduction command, or reverting the
unproven default-path change. Do not edit a status to make CI green: that
converts a visible inconsistency into an invisible false claim.

## Postgres parity (opt-in)

The event store takes either a SQLite path or a `postgresql://` DSN. Translation lives
in `app/db_dialect.py` and is exercised by `tests/test_postgres_parity.py`, which runs
the **same domain flow** against both engines and compares the observable outcome:
run status, evidence count, hash-chain linkage, timeline kinds, pending actions, policy
decisions, and whether a diagnosis was written.

The suite skips unless a server is offered:

```powershell
docker run -d --name signaldsk-pg -e POSTGRES_PASSWORD=signaldsk `
  -e POSTGRES_USER=signaldsk -e POSTGRES_DB=signaldsk -p 55432:5432 postgres:16-alpine

$env:SIGNALDESK_TEST_POSTGRES = "postgresql://signaldsk:signaldsk@127.0.0.1:55432/signaldsk"
.venv-lg\Scripts\python.exe -m pytest -q tests\test_postgres_parity.py
```

What the translation covers, and what it deliberately does not:

| Construct | Postgres form |
|---|---|
| `?` placeholders | `%s`, applied by a connection proxy so no call site can forget |
| `INSERT OR REPLACE` | `INSERT ... ON CONFLICT (id) DO UPDATE SET ...` |
| `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGSERIAL PRIMARY KEY` |
| `PRAGMA table_info` | `information_schema.columns` |
| `cursor.lastrowid` | `INSERT ... RETURNING id` |

**This is a parity check, not a production claim.** It does not test concurrent
writers, connection pooling, migrations on a live database, or backup and restore. The
Postgres-specific concurrency and queue fencing checks are separate opt-in modules, so the
default suite never presents SQLite locking as multi-worker evidence.

## Postgres queue ownership (opt-in)

`tests/test_postgres_queue_concurrency.py` uses separate `Database` instances and connection
pools to exercise two deployment properties against a real server. Eight concurrent clients
must produce one queue claimant, and after an expired lease is reclaimed an old worker's
fencing token must not complete the newer claim. Run it with the same DSN used by the parity
suite:

```powershell
$env:SIGNALDESK_TEST_POSTGRES = "postgresql://signaldsk:signaldsk@127.0.0.1:55432/signaldsk"
.venv-lg\Scripts\python.exe -m pytest -q tests\test_postgres_queue_concurrency.py
```

The test creates uniquely named probe incidents and runs, so it does not drop the shared
schema or erase an operator's existing rows. A missing DSN skips the module with an explicit
message. No skipped result is counted as evidence that multi-worker Postgres is healthy.

## Postgres operations smoke and backup drill

For a single operator-facing command that covers both the migration restart path and queue
ownership checks, run `scripts/postgres_ops_smoke.py`. It requires a real DSN and prints an
explicit skip when `SIGNALDESK_TEST_POSTGRES` is unset:

```powershell
docker compose --env-file .env.drill -p sddrill --profile ops run --rm ops-smoke
```

The Compose `ops` profile keeps the database private while running the harness in the same
image as the API and worker. It does not claim backup success. The dump/restore rehearsal
(`pg_dump` to a custom archive, then `pg_restore` into a temporary database) is documented in
[the Postgres operations runbook](postgres-operations.md). A successful migration smoke does
not imply that an untested backup can be restored.
