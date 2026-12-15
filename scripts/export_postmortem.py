"""Export a self-verifying postmortem from a SignalDesk database.

The API intentionally generates reports on demand. This small operator-facing command makes
the same checked report archivable for a review ticket or incident folder without importing the
FastAPI application or making a model/provider call.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database  # noqa: E402
from app import postmortem  # noqa: E402


def build_report(db_path: str, incident_id: str, run_id: str | None = None) -> dict[str, Any]:
    """Generate and structurally verify one report before it can be exported."""

    db = Database(db_path)
    if db.get_incident(incident_id) is None:
        raise KeyError(incident_id)
    if run_id:
        run = db.get_run(run_id)
        if run is None or run.get("incident_id") != incident_id:
            raise KeyError(run_id)
    report = postmortem.generate(db, incident_id, run_id)
    problems = postmortem.verify(report, db, incident_id)
    if problems:
        raise RuntimeError("postmortem failed self-verification: " + "; ".join(problems[:10]))
    return {**report, "verification": {"ok": True, "problems": []}}


def _payload(report: dict[str, Any], output_format: str) -> str:
    if output_format in {"md", "markdown"}:
        return postmortem.render_markdown(report) + "\n"
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def export_report(report: dict[str, Any], output: Path, output_format: str, *, force: bool) -> None:
    """Atomically write an export and refuse accidental overwrites by default."""

    if output.exists() and not force:
        raise FileExistsError(f"refusing to overwrite existing file: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_payload(report, output_format))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a verified SignalDesk postmortem")
    parser.add_argument("--db", default=os.getenv("SIGNALDESK_DB_PATH", "./data/signaldsk.db"))
    parser.add_argument("--incident", required=True, help="incident id to export")
    parser.add_argument("--run", dest="run_id", help="optional run id to scope the report")
    parser.add_argument("--format", choices=("json", "md", "markdown"), default="json")
    parser.add_argument("--output", type=Path, help="archive path; omit to write to stdout")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)

    try:
        report = build_report(args.db, args.incident, args.run_id)
        content = _payload(report, args.format)
        if args.output is None:
            sys.stdout.write(content)
        else:
            export_report(report, args.output, args.format, force=args.force)
            print(f"exported verified postmortem to {args.output}")
    except (FileExistsError, KeyError, RuntimeError, OSError) as exc:
        print(f"export failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
