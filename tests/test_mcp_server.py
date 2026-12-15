"""Read-only MCP server: tool list, schema checks, happy path, unknown incident."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database, utc_now  # noqa: E402
from app.demo import seed_demo  # noqa: E402
from app.mcp_server import SignalDeskMcpServer, ToolError, serve_stdio  # noqa: E402


@pytest.fixture()
def mcp_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "mcp.db")
    seed_demo(db)
    return db


@pytest.fixture()
def server(mcp_db: Database) -> SignalDeskMcpServer:
    return SignalDeskMcpServer(mcp_db, approval_ttl_seconds=14400)


def test_tools_list_exposes_the_readonly_surface(server: SignalDeskMcpServer):
    names = {tool["name"] for tool in server.list_tools()}
    assert names == {
        "search_runbooks",
        "get_incident_handoff",
        "verify_evidence_chain",
        "generate_postmortem",
        "list_incidents",
    }
    for tool in server.list_tools():
        assert tool["inputSchema"]["type"] == "object"
        assert "properties" in tool["inputSchema"]
        assert tool["inputSchema"].get("additionalProperties") is False


def test_schema_rejects_unknown_and_missing_arguments(server: SignalDeskMcpServer):
    with pytest.raises(ToolError, match="missing required argument"):
        server.call_tool("search_runbooks", {})
    with pytest.raises(ToolError, match="unknown arguments"):
        server.call_tool("search_runbooks", {"query": "timeout", "extra": 1})
    with pytest.raises(ToolError, match="must be an integer"):
        server.call_tool("list_incidents", {"limit": "many"})


def test_search_runbooks_and_list_incidents(server: SignalDeskMcpServer):
    listed = server.call_tool("list_incidents", {"limit": 10})
    assert listed["isError"] is False
    payload = json.loads(listed["content"][0]["text"])
    assert payload["count"] >= 1
    assert all("id" in row for row in payload["incidents"])

    searched = server.call_tool(
        "search_runbooks", {"query": "notification timeout", "limit": 3}
    )
    assert searched["isError"] is False
    body = json.loads(searched["content"][0]["text"])
    assert body["retrieval"].startswith("a0-rrf")
    assert isinstance(body["results"], list)


def test_verify_and_postmortem_on_seeded_incident(server: SignalDeskMcpServer, mcp_db: Database):
    incident_id = mcp_db.list_incidents()[0]["id"]
    # Attach a tiny completed run so handoff/postmortem have something to read.
    run_id = "run-mcp-seed"
    mcp_db.create_run(
        {
            "id": run_id,
            "incident_id": incident_id,
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": utc_now(),
        }
    )
    mcp_db.update_run(
        run_id,
        status="ABSTAINED",
        current_step="synthesis",
        diagnosis="Insufficient evidence.",
        confidence=0.0,
        finished_at=utc_now(),
    )
    mcp_db.add_timeline(incident_id, "step", "triage", {}, run_id)
    mcp_db.add_timeline(incident_id, "abstention", "No accepted citation.", {}, run_id)

    chain = server.call_tool("verify_evidence_chain", {"incident_id": incident_id})
    assert chain["isError"] is False
    assert "valid" in json.loads(chain["content"][0]["text"])

    report = server.call_tool(
        "generate_postmortem", {"incident_id": incident_id, "run_id": run_id, "format": "json"}
    )
    assert report["isError"] is False
    body = json.loads(report["content"][0]["text"])
    assert body["format"] == "json"
    assert body["report"]["incident"]["id"] == incident_id


def test_unknown_incident_is_a_tool_error(server: SignalDeskMcpServer):
    for name, args in (
        ("get_incident_handoff", {"incident_id": "inc-missing"}),
        ("verify_evidence_chain", {"incident_id": "inc-missing"}),
        ("generate_postmortem", {"incident_id": "inc-missing"}),
    ):
        result = server.handle_rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            }
        )
        assert result is not None
        assert result["result"]["isError"] is True
        text = json.loads(result["result"]["content"][0]["text"])
        assert "not found" in json.dumps(text).lower()


def test_stdio_roundtrip_initialize_and_tools_list(server: SignalDeskMcpServer):
    stdin = io.StringIO(
        "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "test", "version": "0"},
                        },
                    }
                ),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            ]
        )
        + "\n"
    )
    stdout = io.StringIO()
    serve_stdio(server, stdin=stdin, stdout=stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    assert lines[0]["result"]["serverInfo"]["name"] == "signaldsk"
    assert {tool["name"] for tool in lines[1]["result"]["tools"]} >= {
        "search_runbooks",
        "list_incidents",
    }
