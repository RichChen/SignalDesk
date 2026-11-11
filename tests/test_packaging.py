"""Packaging contract: the image, the env template, and the dependency list must agree.

Three files describe the same deployment and each one drifts silently:

* ``.dockerignore`` decides what never enters the build context;
* ``.env.example`` claims to list every setting;
* ``requirements.txt`` claims to mirror the runtime dependencies.

A missing line in ``.dockerignore`` leaks a secret into an image. A missing line in
``.env.example`` means a setting nobody knows exists. A missing line in ``requirements.txt``
means the container crashes on first use of a feature that works locally. All three have
already happened in this repository, so they are tests now.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _settings_env_names() -> set[str]:
    """Every environment variable the application actually reads."""

    return set(re.findall(r'os\.getenv\(\s*"([A-Z0-9_]+)"', _read("app/config.py")))


def _env_example_names() -> set[str]:
    names: set[str] = set()
    for line in _read(".env.example").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        names.add(line.split("=", 1)[0].strip())
    return names


def test_env_example_covers_every_setting():
    """A setting absent from the template is a setting nobody discovers."""

    missing = sorted(_settings_env_names() - _env_example_names())

    assert missing == [], f"not documented in .env.example: {missing}"


# Variables that belong to the compose deployment rather than to the application. They are
# read by docker-compose.yml (interpolation) or by the worker CLI, not by app/config.py.
COMPOSE_ONLY = {
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "API_PORT",
    "WORKER_NAME",
}


def test_env_example_has_no_invented_settings():
    """The reverse drift: a template promising a variable nothing reads."""

    extra = sorted(_env_example_names() - _settings_env_names() - COMPOSE_ONLY)

    assert extra == [], f"documented but never read: {extra}"


def test_compose_only_variables_are_used_by_compose():
    """Guard the exemption above: if compose stops using one, the exemption is stale."""

    compose = _read("docker-compose.yml")

    for name in COMPOSE_ONLY:
        assert f"${{{name}" in compose or name in compose, f"compose does not use {name}"


def test_dockerignore_excludes_secrets_and_local_state():
    """Each entry here has a concrete failure behind it."""

    ign = _read(".dockerignore")

    for pattern in (".env", "data/", ".venv/", "__pycache__/", "experiments/", "research/"):
        assert pattern in ign, f".dockerignore does not exclude {pattern}"


def test_dockerignore_still_ships_the_env_template():
    """``.env.*`` would exclude ``.env.example`` too, which is the one file worth shipping."""

    ign = _read(".dockerignore")

    assert "!.env.example" in ign


def _requirement_names(text: str) -> set[str]:
    names: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # TOML dependency lists quote each entry; requirements files do not.
        line = line.strip("\"',")
        # ``uvicorn[standard]`` -> ``uvicorn``; ``psycopg[binary]`` -> ``psycopg``.
        name = re.split(r"[<>=!\[; ]", line, maxsplit=1)[0].strip().lower()
        if name:
            names.add(name)
    return names


def test_requirements_cover_the_runtime_dependencies():
    """The container installs from requirements.txt, not from pyproject."""

    pyproject = _read("pyproject.toml")
    block = pyproject.split("dependencies = [", 1)[1].split("]", 1)[0]
    declared = _requirement_names(block)

    missing = sorted(declared - _requirement_names(_read("requirements.txt")))

    assert missing == [], f"requirements.txt is missing runtime deps: {missing}"


def test_requirements_include_the_postgres_driver():
    """Compose runs on Postgres; without psycopg the container cannot start."""

    assert "psycopg" in _requirement_names(_read("requirements.txt"))


def test_the_image_does_not_copy_local_data():
    """Baking one developer's database into an image ships their incidents everywhere."""

    dockerfile = _read("Dockerfile")

    assert "COPY data" not in dockerfile
    assert "COPY . ." not in dockerfile


def test_the_image_runs_as_a_non_root_user():
    dockerfile = _read("Dockerfile")

    assert re.search(r"^USER\s+(?!root)", dockerfile, re.MULTILINE), "image runs as root"
    assert "useradd" in dockerfile


def test_compose_declares_three_services_and_the_queue_dispatch():
    compose = _read("docker-compose.yml")

    for service in ("postgres:", "api:", "worker:"):
        assert service in compose, f"compose is missing {service}"
    # The split only exists if the API is told to enqueue instead of execute.
    assert "SIGNALDESK_DISPATCH: queue" in compose
    # The worker must recover a crashed peer without external scheduling.
    assert "--recover-every" in compose


def test_compose_does_not_publish_the_database():
    """A published Postgres port is a second, weaker front door."""

    compose = _read("docker-compose.yml")
    postgres_block = compose.split("postgres:", 1)[1].split("api:", 1)[0]

    assert "ports:" not in postgres_block


def test_compose_requires_a_database_password():
    """Defaulting the password would make the "safe" path the insecure one."""

    assert "POSTGRES_PASSWORD:?" in _read("docker-compose.yml")
