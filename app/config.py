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


settings = Settings()

