from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from app.db import Database
from app.investigator import InvestigationEngine


ROOT = Path(__file__).resolve().parent.parent


def _fixture(tmp_path: Path) -> tuple[Path, str, str]:
    db_path = tmp_path / "export.db"
    db = Database(db_path)
    incident_id = "inc-export"
    db.insert_incident(
        {
            "id": incident_id,
            "title": "export fixture",
            "service": "search-index",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "export fixture",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-default",
        }
    )
    engine = InvestigationEngine(db, sleeper=lambda _: None, dispatch="queue")
    run = engine.start(incident_id)
    engine.run(run["id"])
    return db_path, incident_id, run["id"]


def _run_export(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_postmortem.py"), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_cli_exports_verified_json_and_refuses_overwrite(tmp_path: Path):
    db_path, incident_id, run_id = _fixture(tmp_path)
    output = tmp_path / "archive" / "postmortem.json"

    first = _run_export(
        "--db", str(db_path), "--incident", incident_id, "--run", run_id,
        "--output", str(output), "--format", "json",
    )
    assert first.returncode == 0, first.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["verification"] == {"ok": True, "problems": []}
    assert payload["incident"]["id"] == incident_id
    assert [run["id"] for run in payload["runs"]] == [run_id]

    second = _run_export(
        "--db", str(db_path), "--incident", incident_id,
        "--output", str(output), "--format", "json",
    )
    assert second.returncode == 2
    assert "refusing to overwrite" in second.stderr


def test_cli_exports_markdown_and_rejects_foreign_run(tmp_path: Path):
    db_path, incident_id, run_id = _fixture(tmp_path)
    output = tmp_path / "postmortem.md"
    result = _run_export(
        "--db", str(db_path), "--incident", incident_id,
        "--output", str(output), "--format", "md",
    )
    assert result.returncode == 0, result.stderr
    assert "# Postmortem" in output.read_text(encoding="utf-8")

    foreign = _run_export(
        "--db", str(db_path), "--incident", incident_id, "--run", "run-missing",
    )
    assert foreign.returncode == 2
    assert "export failed" in foreign.stderr
