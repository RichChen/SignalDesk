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
5. **Probe and schema routes stay open.** `/api/health` is liveness, `/api/ready` checks store
   reachability, and `/docs` plus `/openapi.json` reveal the API shape rather than tenant data.
   Disable them if an attacker learning the schema matters more than the convenience.
6. **Tenant data is shared at rest.** There is one database and no encryption per tenant;
   isolation is enforced by queries, not by storage.

## Rate limiting (G-28)

Three budgets, because three different problems look similar from the outside:

| Limit | Keyed by | Applied | Default |
|---|---|---|---:|
| `per_ip` | client IP | middleware, **before routing** | 300 / 60s |
| `per_tenant` | verified tenant id | after the key is checked | 120 / 60s |
| `auth_failures` | client IP | on authentication **failure only** | 10 / 60s |

```powershell
$env:SIGNALDESK_RATE_LIMIT = "1"
$env:SIGNALDESK_RATE_LIMIT_PER_IP = "300"
$env:SIGNALDESK_RATE_LIMIT_PER_TENANT = "120"
$env:SIGNALDESK_RATE_LIMIT_AUTH_FAILURES = "10"
$env:SIGNALDESK_RATE_LIMIT_WINDOW = "60"
```

Off by default for the same reason as auth: the test suite and the demo issue many requests
from one client address, and a default budget would make them flaky rather than reveal
anything. **Both belong on for any deployment.**

### Why the three are separate

- **`per_ip` before routing** is the only layer that protects a deployment with auth off, and
  the only layer that stops a flood before it reaches the database or a model call.
- **`per_tenant` after verification** cannot be spoofed. Keying it on the `Authorization`
  header would let anyone invent a token and pick their own bucket.
- **`auth_failures` counts failures only.** Counting successes lets an attacker spend the
  budget on valid traffic and never trip the brute-force limit. Once the budget is gone the
  server answers `429` *before* hashing the candidate secret, so each further guess gets
  cheaper for the attacker and more expensive for nobody.

### What the store protects against, including itself

The first version keyed buckets by the raw `Authorization` header. An attacker sends a
million distinct tokens, the dict grows by a million entries, and the limiter becomes the
denial of service. So:

- buckets are keyed by **verified tenant** or **client IP**, never by an unvalidated header;
- the store has a hard cap (`max_keys`, 10k) with LRU eviction, and touching a key refreshes
  it, so an active caller keeps its bucket while junk is evicted.

`X-Forwarded-For` is **ignored** unless `SIGNALDESK_TRUST_FORWARDED_FOR=1`. Any client can
send that header, so trusting it by default would let an attacker create a fresh bucket per
request — a limiter its own key can spoof looks like protection while providing none. Only
enable it behind a proxy that overwrites the header.

### Verified against a live server

With `auth=1`, `per_ip=5`, `per_tenant=4`, `auth_failures=3`:

```
token requests  -> 200, 200, 200, 200, 429, 429   (tenant budget of 4)
health x5       -> 200, 200, 200, 200, 200        (probe never limited)
bad token x6    -> 401, 401, 401, 429, 429, 429   (failure budget of 3)
429 headers     -> Retry-After: 20, X-RateLimit-Limit: 3, X-RateLimit-Remaining: 0
health while blocked -> 200
```

`/api/health` reports the posture (`auth_required`, `rate_limit_enabled`, `dispatch`,
`memory_in_diagnosis`), because a protected deployment and an open one look identical from
outside until someone checks.

### The limit of this implementation

**The store is in-process.** With N worker processes the effective budget is roughly N times
the configured value, and no process sees what another has spent. That is acceptable for
slowing brute force and absorbing floods — both are attacks that hit every process — but it is
**not** a strict global quota. A strict quota needs a shared store (Redis, or the database at
the cost of a write per request). This is stated here rather than left implied.

Also uncovered: no per-endpoint weighting (a cheap `GET` and an expensive `investigate` cost
the same token), and no cost accounting for model calls, which dominate real latency.
