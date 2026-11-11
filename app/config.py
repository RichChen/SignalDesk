from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path(os.getenv("SIGNALDESK_DB_PATH", "./data/signaldsk.db"))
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
    # CORS defaults to same-origin only. A wildcard plus credentials would let any site on
    # the internet read authenticated responses.
    cors_origins: tuple[str, ...] = tuple(
        item.strip()
        for item in os.getenv("SIGNALDESK_CORS_ORIGINS", "").split(",")
        if item.strip()
    )
    workflow_backend: str = os.getenv("SIGNALDESK_WORKFLOW_BACKEND", "inprocess")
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

