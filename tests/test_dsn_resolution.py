"""The DSN must survive the trip from environment to dialect.

This is the regression suite for a bug that cost more time than it should have: the setting
was typed ``Path``, so ``Path("postgresql://h/db")`` normalised to ``postgresql:/h/db``, the
dialect check no longer recognised it, and the store fell back to SQLite. In a compose
deployment that produced **two private SQLite databases** — one in the API container and one
in the worker — so the API queued work the worker could never see, while every health check
reported success.

Two properties prevent that from recurring:

* ``settings.db_path`` is a string, so nothing normalises the URL;
* ``dialect_for`` refuses anything that looks like a DSN but is malformed, instead of quietly
  treating it as a filename.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings, settings
from app.db_dialect import PostgresDialect, SqliteDialect, dialect_for

DSN = "postgresql://user:pass@host:5432/db"


def test_settings_db_path_is_a_string():
    """A ``Path`` here is the bug, not a detail: it silently rewrites the URL."""

    assert isinstance(settings.db_path, str)
    field_type = Settings.__dataclass_fields__["db_path"].type
    assert field_type in (str, "str"), field_type


def test_a_dsn_survives_settings_without_losing_a_slash():
    env = {"SIGNALDESK_DB_PATH": DSN}
    previous = os.environ.get("SIGNALDESK_DB_PATH")
    os.environ["SIGNALDESK_DB_PATH"] = DSN
    try:
        # Settings reads the environment when the dataclass is constructed.
        from importlib import reload

        import app.config as config_module

        reload(config_module)
        assert config_module.Settings().db_path == DSN
    finally:
        if previous is None:
            os.environ.pop("SIGNALDESK_DB_PATH", None)
        else:
            os.environ["SIGNALDESK_DB_PATH"] = previous
        from importlib import reload

        import app.config as config_module

        reload(config_module)


def test_path_normalisation_really_does_break_the_url():
    """Documents the trap itself, so nobody reintroduces it "for tidiness".

    Platform-dependent detail (worth knowing): on posix ``Path`` collapses ``//`` to ``/``;
    on Windows it also flips the separators to backslashes. Both destroy the scheme, so the
    assertion is about what survives rather than an exact string.
    """

    normalised = str(Path(DSN))
    assert "://" not in normalised, normalised
    assert normalised != DSN
    with pytest.raises(ValueError):
        dialect_for(normalised)


def test_a_well_formed_dsn_selects_postgres():
    assert isinstance(dialect_for(DSN), PostgresDialect)
    assert isinstance(dialect_for("postgres://h/db"), PostgresDialect)


@pytest.mark.parametrize(
    "value",
    [
        "postgresql:/host/db",  # the normalised form
        "postgres:/host/db",
        "postgresql:host/db",
    ],
)
def test_a_normalised_dsn_raises_instead_of_falling_back(value: str):
    """Silently becoming SQLite is how a deployment splits its own database in two."""

    with pytest.raises(ValueError) as excinfo:
        dialect_for(value)

    assert "malformed" in str(excinfo.value).lower() or "postgres" in str(excinfo.value).lower()


def test_an_unsupported_scheme_raises():
    with pytest.raises(ValueError):
        dialect_for("mysql://host/db")


def test_plain_paths_still_select_sqlite(tmp_path: Path):
    assert isinstance(dialect_for(str(tmp_path / "x.db")), SqliteDialect)
    assert isinstance(dialect_for("./data/x.db"), SqliteDialect)
    assert isinstance(dialect_for("x.db"), SqliteDialect)


def test_windows_paths_are_not_mistaken_for_dsns(tmp_path: Path):
    """``C:\\\\data\\\\x.db`` contains a colon; it must stay a SQLite file."""

    windowsish = r"C:\data\signaldsk.db"
    assert isinstance(dialect_for(windowsish), SqliteDialect)
