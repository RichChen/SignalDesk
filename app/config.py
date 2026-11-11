from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    # A file path means SQLite; a ``postgresql://`` URL means Postgres.
    #
    # This must stay a **string**, not a Path: ``Path("postgresql://host/db")`` collapses the
    # double slash and produces ``postgresql:/host/db``, which no longer looks like a DSN. The
    # dialect then fell back to SQLite, and a two-container deployment ended up with two
    # private SQLite files that could not see each other's queue. That is the worst shape of
    # bug — everything reports healthy while the API and the worker disagree about reality.
    db_path: str = os.getenv("SIGNALDESK_DB_PATH", "./data/signaldsk.db")
    llm_base_url: str = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    llm_api_key: str = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    llm_model: str = os.getenv("SIGNALDESK_LLM_MODEL", "")
    llm_timeout_seconds: float = float(os.getenv("SIGNALDESK_LLM_TIMEOUT_SECONDS", "30"))
    abstention_policy: str = os.getenv("SIGNALDESK_ABSTENTION_POLICY", "")
    # G-13 is passed, so approved memory may enter the diagnosis context. It stays an
    # explicit opt-in because the measured configuration pairs it with the abstention
    # prompt, and that prompt changes the wording of every diagnosis — a case mix this
    # project has not evaluated. Wiring it on by default would change behaviour for
    # incidents nobody has measured.
    memory_in_diagnosis: bool = os.getenv("SIGNALDESK_MEMORY_IN_DIAGNOSIS", "false").strip().lower() in {"1", "true", "yes", "on"}
    # Multi-tenancy and API-key auth. Off by default so the offline demo keeps working with
    # no setup; **on for any deployment that is reachable from a network**, because with it
    # off every endpoint is open and every read returns every tenant's data.
    auth_required: bool = os.getenv("SIGNALDESK_AUTH_REQUIRED", "false").strip().lower() in {"1", "true", "yes", "on"}
    # Rate limiting, off by default for the same reason as auth: the demo and the test suite
    # issue many requests from one client address, and a default budget would make them flaky
    # rather than reveal anything. Turn both on for a deployment.
    rate_limit_enabled: bool = os.getenv("SIGNALDESK_RATE_LIMIT", "false").strip().lower() in {"1", "true", "yes", "on"}
    rate_limit_window_seconds: float = float(os.getenv("SIGNALDESK_RATE_LIMIT_WINDOW", "60"))
    rate_limit_per_ip: int = int(os.getenv("SIGNALDESK_RATE_LIMIT_PER_IP", "300"))
    rate_limit_per_tenant: int = int(os.getenv("SIGNALDESK_RATE_LIMIT_PER_TENANT", "120"))
    rate_limit_auth_failures: int = int(os.getenv("SIGNALDESK_RATE_LIMIT_AUTH_FAILURES", "10"))
    # Only set this behind a proxy that overwrites X-Forwarded-For. Otherwise the header is
    # attacker-controlled and keying the limit on it defeats the limit.
    trust_forwarded_for: bool = os.getenv("SIGNALDESK_TRUST_FORWARDED_FOR", "false").strip().lower() in {"1", "true", "yes", "on"}
    # Action execution is opt-in. "off" preserves the original behaviour: approving records an
    # intent and nothing runs. "simulate" executes against the simulated executor, which records
    # a before/after and mutates nothing. There is no "real" mode, because none exists yet.
    action_execution_mode: str = os.getenv("SIGNALDESK_ACTION_EXECUTION", "off").strip().lower()
    # An approval states something true at a moment. Past this window it stops counting, so an
    # action approved during one incident cannot be executed against a system that has moved on.
    approval_ttl_seconds: int = int(os.getenv("SIGNALDESK_APPROVAL_TTL_SECONDS", "14400"))
    # CORS defaults to same-origin only. A wildcard plus credentials would let any site on
    # the internet read authenticated responses.
    cors_origins: tuple[str, ...] = tuple(
        item.strip()
        for item in os.getenv("SIGNALDESK_CORS_ORIGINS", "").split(",")
        if item.strip()
    )
    workflow_backend: str = os.getenv("SIGNALDESK_WORKFLOW_BACKEND", "inprocess")
    # How a started run is executed: "thread" inside the API process (single-process demo),
    # or "queue" where a separate worker claims it. With "queue" the API writes the run and
    # queue rows and returns immediately, which is the only shape that survives an API
    # restart mid-investigation.
    dispatch: str = os.getenv("SIGNALDESK_DISPATCH", "thread").strip().lower()
    temporal_target: str = os.getenv("SIGNALDESK_TEMPORAL_TARGET", "127.0.0.1:7233")
    temporal_namespace: str = os.getenv("SIGNALDESK_TEMPORAL_NAMESPACE", "default")
    temporal_task_queue: str = os.getenv("SIGNALDESK_TEMPORAL_TASK_QUEUE", "signaldsk")
    prometheus_url: str = os.getenv("SIGNALDESK_PROMETHEUS_URL", "")
    prometheus_enabled: bool = os.getenv("SIGNALDESK_PROMETHEUS_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    prometheus_query: str = os.getenv("SIGNALDESK_PROMETHEUS_QUERY", "")
    prometheus_timeout_seconds: float = float(os.getenv("SIGNALDESK_PROMETHEUS_TIMEOUT_SECONDS", "5"))
    loki_url: str = os.getenv("SIGNALDESK_LOKI_URL", "")
    loki_enabled: bool = os.getenv("SIGNALDESK_LOKI_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    loki_query: str = os.getenv("SIGNALDESK_LOKI_QUERY", "")
    loki_timeout_seconds: float = float(os.getenv("SIGNALDESK_LOKI_TIMEOUT_SECONDS", "5"))
    loki_limit: int = int(os.getenv("SIGNALDESK_LOKI_LIMIT", "100"))
    github_url: str = os.getenv("SIGNALDESK_GITHUB_URL", "https://api.github.com")
    github_enabled: bool = os.getenv("SIGNALDESK_GITHUB_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    github_repo: str = os.getenv("SIGNALDESK_GITHUB_REPO", "")
    github_base_ref: str = os.getenv("SIGNALDESK_GITHUB_BASE_REF", "")
    github_head_ref: str = os.getenv("SIGNALDESK_GITHUB_HEAD_REF", "")
    github_token: str = os.getenv("SIGNALDESK_GITHUB_TOKEN", "")
    github_timeout_seconds: float = float(os.getenv("SIGNALDESK_GITHUB_TIMEOUT_SECONDS", "5"))
    github_max_files: int = int(os.getenv("SIGNALDESK_GITHUB_MAX_FILES", "5"))


settings = Settings()

