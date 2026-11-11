# Authentication and tenant isolation (G-27)

The product had no notion of who was calling. Every endpoint was open, and every read
returned every tenant's incidents — so the first network-reachable deployment would have
leaked other people's data. This document covers what changed, how it is verified, and what
it still does not protect.

## Turning it on

```powershell
$env:SIGNALDESK_AUTH_REQUIRED = "1"
$env:SIGNALDESK_CORS_ORIGINS = "https://app.example.com"
```

Auth is **off by default** so the offline demo needs no setup. It must be on for anything
reachable from a network. With it off, every endpoint is anonymous — that is the demo mode,
not a supported deployment.

## Keys

A key looks like `sdk.<key_id>.<secret>`. The separator is a dot because the secret comes
from `secrets.token_urlsafe`, whose alphabet includes `-` and `_`; using an underscore as the
separator (the first attempt) made a legitimate key unparseable whenever the random secret
contained one. The tenancy tests caught it.

- **Stored hashed.** Only `sha256(secret)` is persisted. There is deliberately no "show the
  key again" path, so a database dump cannot be replayed as credentials.
- **Revocable, not deletable.** Revocation sets `revoked_at`; the row stays for audit.
- **Uniform failure.** A wrong secret, an unknown key id and a revoked key all produce the
  same `AuthError`, and the secret comparison uses `hmac.compare_digest`. Distinguishing
  them, or comparing in variable time, tells an attacker that a key was once real.

| Role | Reads | Writes | Queue health |
|---|---|---|---|
| `viewer` | yes | no | no |
| `operator` | yes | yes | no |
| `admin` | yes | yes | yes |

## Authorization happens at the resource

Every incident-scoped endpoint resolves the incident through one guard before touching
anything else:

```python
def _guard_incident(principal, incident_id):
    incident = db.get_incident(incident_id)
    if incident is None or str(incident.get("tenant_id")) != principal.tenant_id:
        raise HTTPException(404, "incident not found")
```

**A foreign incident returns 404, never 403.** A 403 confirms that the id exists, which is a
cross-tenant leak even without returning the body. The same reasoning applies to actions:
`approve` looks up the action, authorizes its incident, and only then changes state.

The alternative design — adding `AND tenant_id = ?` to each of the thirty statements in
`db.py` — was rejected because it fails **open**: the first new query that forgets the clause
leaks. A single chokepoint fails closed.

## What the tests enforce

`tests/test_authz_routes.py` walks the FastAPI router rather than trusting a hand-written
list:

- every route except a documented allow-list must take a `principal` dependency, so an
  endpoint added without auth fails the build;
- every route whose path contains `{incident_id}` must contain a `_guard_incident` call —
  accepting a principal and forgetting to use it is otherwise invisible;
- every write route must call `_guard_write`.

That walk found two real gaps on first run: `/evidence/review` and `/evidence/verify` were
unguarded, and those are exactly the endpoints that return evidence content.

`tests/test_auth_e2e.py` then goes through `TestClient` with auth switched on, because a
`Depends` default of `None` is precisely the thing that silently becomes anonymous access. A
request with no token gets `401` with `WWW-Authenticate: Bearer`; a forged token gets `401`; a
viewer gets `403` on write; a foreign incident gets `404`.

## Residual risk — read this before exposing anything

1. **`db.py` is not tenant-aware.** Isolation depends on every endpoint going through the
   guard. The router walk makes that testable, but it is a convention backed by a test, not a
   database constraint. Postgres row-level security would make it structural and has not been
   attempted.
2. **No rate limiting and no lockout.** A key can be brute-forced as fast as the network
   allows. 24 bytes of entropy in the secret makes guessing impractical, but nothing slows an
   attacker down.
3. **No rotation story.** Keys are created and revoked; there is no overlap window for a
   graceful rotation.
4. **CORS is same-origin by default now.** The previous `allow_origins=["*"]` let any site
   read authenticated responses. If you set `SIGNALDESK_CORS_ORIGINS`, list exact origins —
   never `*`.
5. **`/docs` and `/openapi.json` stay open.** They reveal the shape of the API, not data.
   Disable them if an attacker learning the schema matters more than the convenience.
6. **Tenant data is shared at rest.** There is one database and no encryption per tenant;
   isolation is enforced by queries, not by storage.
