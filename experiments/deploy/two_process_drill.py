"""Two-process deployment drill: API writes the run, a separate worker executes it.

Every piece has been tested in isolation — the dialect, idempotency, the queue, the pool,
auth, rate limiting — and none of them has been run *together*. Assembly is where wiring
mistakes live: a run that is queued but never claimed, a worker that writes to a different
database, an API that still executes inline because a default was not threaded through.

This script runs the real thing:

1. start ``uvicorn app.main:app`` with ``SIGNALDESK_DISPATCH=queue``
2. create an incident over HTTP and trigger an investigation
3. assert the API returned immediately with a ``QUEUED`` run and **no** diagnosis
4. start ``python -m app.worker --once`` as a **separate process**
5. assert the run reaches ``AWAITING_APPROVAL`` with evidence and a valid hash chain

Step 3 is the important one: without ``dispatch=queue`` the API would run the FSM in a thread
and step 4 would have nothing to claim, which is exactly the mistake this drill exists to
catch. Run it with:

    .venv-lg\\Scripts\\python.exe experiments\\deploy\\two_process_drill.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PYTHON = ROOT / ".venv-lg" / "Scripts" / "python.exe"
WORKDIR = ROOT / "data" / "drill"
DB_PATH = WORKDIR / "drill.db"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait(url: str, *, timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"service did not become ready: {url}")


def _call(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            return exc.code, json.loads(payload or b"null")
        except Exception:
            return exc.code, payload.decode(errors="replace")[:200]


def env(**overrides: str) -> dict[str, str]:
    base = dict(os.environ)
    base.update(
        {
            "SIGNALDESK_DB_PATH": str(DB_PATH),
            "SIGNALDESK_DISPATCH": "queue",
            "SIGNALDESK_AUTH_REQUIRED": "0",
            "SIGNALDESK_RATE_LIMIT": "0",
            # The deterministic provider keeps the drill free and offline.
            "SIGNALDESK_LLM_BASE_URL": "",
            "SIGNALDESK_LLM_API_KEY": "",
            "SIGNALDESK_LLM_MODEL": "",
        }
    )
    base.update(overrides)
    return base


def run() -> dict[str, Any]:
    WORKDIR.mkdir(parents=True, exist_ok=True)
    for path in (DB_PATH, DB_PATH.with_suffix(".db-wal"), DB_PATH.with_suffix(".db-shm")):
        path.unlink(missing_ok=True)

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    api_log = WORKDIR / "api.log"
    api = subprocess.Popen(
        [str(PYTHON), "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=env(),
        stdout=api_log.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    result: dict[str, Any] = {"port": port}
    try:
        _wait(f"{base}/api/health")
        status, health = _call(f"{base}/api/health")
        result["health"] = health
        assert status == 200
        assert health["dispatch"] == "queue", f"API is not in queue mode: {health}"

        # 1. Open an incident and ask for an investigation.
        status, incident = _call(
            f"{base}/api/incidents",
            method="POST",
            body={
                "title": "drill: queue depth alert",
                "service": "queue-consumer",
                "severity": "SEV2",
                "summary": "consumer lag doubled",
            },
            headers={"Idempotency-Key": "drill-incident-1"},
        )
        result["incident_status"] = status
        assert status == 201, incident
        incident_id = incident["id"]

        status, run = _call(f"{base}/api/incidents/{incident_id}/investigate", method="POST")
        result["investigate_status"] = status
        assert status == 200, run
        run_id = run["id"]
        result["run_id"] = run_id

        # 2. The API must not have executed anything. This is the property that makes a
        # separate worker meaningful, and the one a forgotten default silently breaks.
        status, detail = _call(f"{base}/api/incidents/{incident_id}")
        result["run_status_after_api"] = detail["runs"][0]["status"]
        result["evidence_after_api"] = len(detail["evidence"])
        result["diagnosis_after_api"] = bool(detail["runs"][0]["diagnosis"])
        assert detail["runs"][0]["status"] == "QUEUED", detail["runs"][0]
        assert detail["evidence"] == [], "the API executed the investigation inline"
        assert not detail["runs"][0]["diagnosis"]

        status, queue = _call(f"{base}/api/queue")
        result["queue_before_worker"] = queue
        assert queue["pending"] == 1, queue

        # 3. A separate process does the work.
        worker_log = WORKDIR / "worker.log"
        worker = subprocess.run(
            [str(PYTHON), "-m", "app.worker", "--once", "--name", "drill-worker"],
            cwd=ROOT,
            env=env(),
            capture_output=True,
            text=True,
            timeout=180,
        )
        worker_log.write_text(worker.stdout + worker.stderr, encoding="utf-8")
        result["worker_stdout"] = worker.stdout.strip()
        assert worker.returncode == 0, worker.stderr[:400]

        # 4. The same run is now finished, with a chain the API can verify.
        status, detail = _call(f"{base}/api/incidents/{incident_id}")
        final = detail["runs"][0]
        result["run_status_after_worker"] = final["status"]
        result["evidence_after_worker"] = len(detail["evidence"])
        result["diagnosis_after_worker"] = bool(final["diagnosis"])
        assert final["status"] == "AWAITING_APPROVAL", final
        assert final["diagnosis"], "no diagnosis was written"
        assert len(detail["evidence"]) >= 5, detail["evidence"]

        status, chain = _call(f"{base}/api/incidents/{incident_id}/evidence/verify")
        result["chain_valid"] = chain["valid"]
        result["chain_checked"] = chain["checked"]
        assert chain["valid"] is True, chain

        status, queue = _call(f"{base}/api/queue")
        result["queue_after_worker"] = queue
        assert queue["done"] == 1 and queue["pending"] == 0, queue

        # 5. Approval still requires a human, and the API is the one that records it.
        actions = detail["actions"]
        assert actions and actions[0]["status"] == "PENDING", actions
        status, approved = _call(f"{base}/api/actions/{actions[0]['id']}/approve", method="POST")
        result["approve_status"] = status
        result["action_after_approve"] = approved["status"]
        assert status == 200 and approved["status"] == "APPROVED"

        result["ok"] = True
    finally:
        api.terminate()
        try:
            api.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover
            api.kill()
        if api_log.exists():
            result["api_log_tail"] = api_log.read_text(encoding="utf-8", errors="replace")[-800:]
    return result


def main() -> int:
    try:
        result = run()
    except AssertionError as exc:
        print(json.dumps({"ok": False, "failure": str(exc)[:600]}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # Keep the artefacts: the drill is evidence, and a re-run is cheap.
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
