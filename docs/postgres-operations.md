# Postgres operations runbook

This repository treats Postgres as an opt-in deployment dependency. SQLite remains the
offline default. A test or smoke command without `SIGNALDESK_TEST_POSTGRES` must report
`SKIP`; it must not turn a SQLite run into evidence about Postgres.

## Start an isolated drill

The Compose file keeps Postgres on the private Compose network. Start the stack with a
throw-away environment file:

```powershell
docker compose --env-file .env.drill -p sddrill up -d --build postgres api worker
```

Run the migration and queue ownership smoke inside the application image (so no database
port needs to be published):

```powershell
docker compose --env-file .env.drill -p sddrill --profile ops run --rm ops-smoke
```

The harness runs `Database.init_schema()` repeatedly, verifies the additive columns, races
eight real Postgres clients for one queue row, and then checks that a reclaimed lease rotates
the fencing token and rejects the stale worker. A successful line says `PASS ... (real
Postgres server)`. If no DSN is supplied it says `SKIP` and exits without claiming evidence.

To run the same checks from a host with `psycopg` installed, use a Postgres server that is
actually reachable from the host. The default Compose file deliberately does **not** publish
port 5432, so the container command above is the authoritative drill for this repository. If
you explicitly add a temporary host port mapping, or point at an independently managed local
server, set the DSN and invoke:

```powershell
$env:SIGNALDESK_TEST_POSTGRES = "postgresql://signaldsk:<password>@127.0.0.1:<published-port>/signaldsk"
python scripts/postgres_ops_smoke.py
python -m pytest -q tests/test_postgres_queue_concurrency.py tests/test_schema_concurrency.py
```

The second command also skips explicitly when the DSN is absent. The queue probe creates
uniquely named rows and does not drop tables; use an isolated database for destructive test
modules such as `tests/test_postgres_parity.py`.

## Backup and restore drill

Backups are taken from the Postgres container, not from the API or worker filesystem. Create
a directory outside the image and write a custom-format archive:

```powershell
New-Item -ItemType Directory -Force .\backups | Out-Null
docker compose --env-file .env.drill -p sddrill exec -T postgres `
  pg_dump -Fc -U signaldsk -d signaldsk > .\backups\signaldsk-$(Get-Date -Format yyyyMMdd-HHmmss).dump
```

Restore into a temporary database before considering an archive usable. The commands below
keep the live `signaldsk` database untouched:

```powershell
docker compose --env-file .env.drill -p sddrill exec -T postgres `
  createdb -U signaldsk signaldsk_restore
# pg_restore consumes a binary archive. Run this one command through cmd.exe because
# PowerShell reserves the `<` operator instead of forwarding it as stdin.
cmd /c "docker compose --env-file .env.drill -p sddrill exec -T postgres pg_restore --exit-on-error --no-owner -U signaldsk -d signaldsk_restore < backups\latest.dump"
docker compose --env-file .env.drill -p sddrill exec -T postgres `
  psql -At -U signaldsk -d signaldsk_restore -c "SELECT count(*) FROM incidents;"
docker compose --env-file .env.drill -p sddrill exec -T postgres `
  dropdb -U signaldsk signaldsk_restore
```

The restore is a drill only: validate expected table counts and a known probe row before
using an archive for a real recovery. Keep archives in an access-controlled backup system;
the Compose volume is durable storage, not a backup policy.

### Latest isolated drill

On 2026-11-13, the throw-away `sdrestore` Compose project completed the migration/queue smoke,
then wrote probe `backup-probe-20261113234821`, created a 28,171-byte custom-format archive,
and restored it into `signaldsk_restore`. The source and restored databases each exposed 16
public tables, and the probe row was present after restore. The temporary restore database,
archive, volume, network, and containers were removed afterward. This is repeatable local
evidence for the runbook; it does not claim a production retention or recovery policy.

## Migration and rollback notes

Schema bootstrap is additive and runs on every API/worker start. Postgres startup takes a
session advisory lock around `CREATE TABLE` and `ALTER TABLE`, commits before releasing it,
and then the process continues. The smoke harness exercises this restart path, while
`tests/test_schema_concurrency.py` starts several real processes together.

There is no automatic destructive migration or rollback. Take a verified dump before a
release that changes schema, deploy the image, let the first process apply additive changes,
and confirm `/api/ready` plus the smoke harness before sending traffic. If a migration needs
data transformation or removal, add an explicit, reviewed migration step and rehearse it on
the restored temporary database first.
