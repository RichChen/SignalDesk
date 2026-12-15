from __future__ import annotations

from app.config import _default_seed_demo


def test_local_sqlite_thread_defaults_to_demo_seed(monkeypatch):
    monkeypatch.delenv("SIGNALDESK_SEED_DEMO", raising=False)
    monkeypatch.setenv("SIGNALDESK_DISPATCH", "thread")
    monkeypatch.setenv("SIGNALDESK_DB_PATH", "./data/local.db")
    assert _default_seed_demo() is True


def test_queue_and_postgres_paths_do_not_seed_by_default(monkeypatch):
    monkeypatch.delenv("SIGNALDESK_SEED_DEMO", raising=False)
    monkeypatch.setenv("SIGNALDESK_DISPATCH", "queue")
    monkeypatch.setenv("SIGNALDESK_DB_PATH", "./data/local.db")
    assert _default_seed_demo() is False
    monkeypatch.setenv("SIGNALDESK_DISPATCH", "thread")
    monkeypatch.setenv("SIGNALDESK_DB_PATH", "postgresql://db/signaldsk")
    assert _default_seed_demo() is False


def test_explicit_seed_override_is_honoured(monkeypatch):
    monkeypatch.setenv("SIGNALDESK_SEED_DEMO", "1")
    monkeypatch.setenv("SIGNALDESK_DISPATCH", "queue")
    assert _default_seed_demo() is True
    monkeypatch.setenv("SIGNALDESK_SEED_DEMO", "0")
    assert _default_seed_demo() is False
