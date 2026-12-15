from __future__ import annotations

from dataclasses import replace

import pytest

from app.config import Settings


def test_settings_reject_unknown_execution_paths():
    base = Settings()
    with pytest.raises(ValueError, match="DISPATCH"):
        replace(base, dispatch="mystery").validate()
    with pytest.raises(ValueError, match="WORKFLOW_BACKEND"):
        replace(base, workflow_backend="mystery").validate()
    with pytest.raises(ValueError, match="ACTION_EXECUTION"):
        replace(base, action_execution_mode="real").validate()


def test_settings_require_connector_configuration_when_enabled():
    base = Settings()
    with pytest.raises(ValueError, match="PROMETHEUS_URL"):
        replace(base, prometheus_enabled=True, prometheus_url="").validate()
    with pytest.raises(ValueError, match="LOKI_URL"):
        replace(base, loki_enabled=True, loki_url="").validate()
    with pytest.raises(ValueError, match="GITHUB_REPO"):
        replace(base, github_enabled=True, github_repo="").validate()


def test_settings_reject_invalid_limits_and_abstention_floor():
    base = Settings()
    with pytest.raises(ValueError, match="RATE_LIMIT_WINDOW"):
        replace(base, rate_limit_window_seconds=0).validate()
    with pytest.raises(ValueError, match="ABSTENTION_CONFIDENCE_FLOOR"):
        replace(base, abstention_confidence_floor=1.1).validate()
    with pytest.raises(ValueError, match="APPROVAL_TTL"):
        replace(base, approval_ttl_seconds=-1).validate()
