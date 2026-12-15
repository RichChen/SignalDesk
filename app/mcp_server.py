"""Read-only MCP server for SignalDesk (stdio JSON-RPC, zero extra deps).

Exposes investigation helpers to MCP clients (Cursor / Claude Code) without
bypassing the approval gate. No tool here executes remediation or other
high-risk writes.

Transport: newline-delimited JSON-RPC 2.0 on stdin/stdout (MCP stdio).
Protocol surface: ``initialize``, ``tools/list``, ``tools/call``,
``ping``, plus ``notifications/initialized`` (ignored).
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any, Callable

from . import postmortem
from . import replay
from .config import settings
from .db import Database
from .retrieval import A0RRFKnowledgeRetriever

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "signaldsk", "version": "0.1.0"}


class ToolError(Exception):
    """Raised for tool-level failures that should surface as ``isError`` results."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any]

    def list_entry(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


def _json_text(payload: Any) -> list[dict[str, Any]]:
    return [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2, default=str)}]


class SignalDeskMcpServer:
    """In-process tool registry backed by the same Database / retrieval contracts."""

    def __init__(self, db: Database | None = None, *, approval_ttl_seconds: int | None = None):
        self.db = db or Database(settings.db_path)
        self.knowledge = A0RRFKnowledgeRetriever(self.db)
        self.approval_ttl_seconds = (
            settings.approval_ttl_seconds if approval_ttl_seconds is None else approval_ttl_seconds
        )
        self.tools = {tool.name: tool for tool in self._build_tools()}

    def _build_tools(self) -> list[Tool]:
        return [
            Tool(
                name="search_runbooks",
                description="Search versioned runbooks with the default A0-RRF retriever (read-only).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Free-text search query"},
                        "service": {
                            "type": "string",
                            "description": "Optional service filter",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 20,
                            "default": 5,
                            "description": "Maximum results to return",
                        },
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                handler=self.search_runbooks,
            ),
            Tool(
                name="get_incident_handoff",
                description="Build a shift handoff card for an incident/run from the verified replay artifact.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "incident_id": {"type": "string"},
                        "run_id": {
                            "type": "string",
                            "description": "Optional run id; defaults to the latest run for the incident",
                        },
                    },
                    "required": ["incident_id"],
                    "additionalProperties": False,
                },
                handler=self.get_incident_handoff,
            ),
            Tool(
                name="verify_evidence_chain",
                description="Verify the SHA-256 evidence hash chain for one incident.",
                input_schema={
                    "type": "object",
                    "properties": {"incident_id": {"type": "string"}},
                    "required": ["incident_id"],
                    "additionalProperties": False,
                },
                handler=self.verify_evidence_chain,
            ),
            Tool(
                name="generate_postmortem",
                description="Generate a citation-bound postmortem from persisted timeline/evidence (no model call).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "incident_id": {"type": "string"},
                        "run_id": {"type": "string"},
                        "format": {
                            "type": "string",
                            "enum": ["json", "md"],
                            "default": "json",
                        },
                    },
                    "required": ["incident_id"],
                    "additionalProperties": False,
                },
                handler=self.generate_postmortem,
            ),
            Tool(
                name="list_incidents",
                description="List incidents currently stored in the local SignalDesk database.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 200,
                            "default": 50,
                        }
                    },
                    "additionalProperties": False,
                },
                handler=self.list_incidents,
            ),
        ]

    def list_tools(self) -> list[dict[str, Any]]:
        return [tool.list_entry() for tool in self.tools.values()]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        tool = self.tools.get(name)
        if tool is None:
            raise ToolError(f"unknown tool: {name}")
        args = arguments or {}
        if not isinstance(args, dict):
            raise ToolError("arguments must be an object")
        self._validate_arguments(tool, args)
        try:
            result = tool.handler(**args)
        except TypeError as exc:
            raise ToolError(f"invalid arguments for {name}: {exc}") from exc
        return {"content": _json_text(result), "isError": False}

    def _validate_arguments(self, tool: Tool, args: dict[str, Any]) -> None:
        schema = tool.input_schema
        required = schema.get("required") or []
        for key in required:
            if key not in args:
                raise ToolError(f"missing required argument: {key}")
        if schema.get("additionalProperties") is False:
            allowed = set((schema.get("properties") or {}).keys())
            unknown = sorted(set(args) - allowed)
            if unknown:
                raise ToolError(f"unknown arguments: {', '.join(unknown)}")
        properties = schema.get("properties") or {}
        for key, value in args.items():
            prop = properties.get(key) or {}
            expected = prop.get("type")
            if expected == "string" and not isinstance(value, str):
                raise ToolError(f"{key} must be a string")
            if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
                raise ToolError(f"{key} must be an integer")
            if "enum" in prop and value not in prop["enum"]:
                raise ToolError(f"{key} must be one of {prop['enum']}")
            if expected == "integer":
                if "minimum" in prop and value < prop["minimum"]:
                    raise ToolError(f"{key} must be >= {prop['minimum']}")
                if "maximum" in prop and value > prop["maximum"]:
                    raise ToolError(f"{key} must be <= {prop['maximum']}")

    def search_runbooks(self, query: str, service: str | None = None, limit: int = 5) -> dict[str, Any]:
        if not str(query).strip():
            raise ToolError("query must not be empty")
        limit = int(limit)
        results = self.knowledge.search(str(query), service, limit)
        return {
            "query": query,
            "service": service,
            "retrieval": "a0-rrf/tfidf-fallback",
            "results": results,
        }

    def get_incident_handoff(self, incident_id: str, run_id: str | None = None) -> dict[str, Any]:
        incident = self.db.get_incident(incident_id)
        if incident is None:
            raise ToolError(f"incident not found: {incident_id}")
        resolved_run_id = run_id
        if not resolved_run_id:
            runs = self.db.list_runs(incident_id)
            if not runs:
                raise ToolError(f"no runs for incident: {incident_id}")
            resolved_run_id = runs[0]["id"]
        run = self.db.get_run(resolved_run_id)
        if run is None or run.get("incident_id") != incident_id:
            raise ToolError(f"run not found for incident: {resolved_run_id}")
        artifact = replay.build(self.db, run_id=resolved_run_id)
        if not artifact["verification"]["ok"]:
            raise ToolError(
                {
                    "detail": "replay artifact failed self-verification",
                    "problems": artifact["verification"]["problems"][:10],
                }
            )
        return replay.handoff(
            self.db, artifact, approval_ttl_seconds=self.approval_ttl_seconds
        )

    def verify_evidence_chain(self, incident_id: str) -> dict[str, Any]:
        if self.db.get_incident(incident_id) is None:
            raise ToolError(f"incident not found: {incident_id}")
        return self.db.verify_evidence_chain(incident_id)

    def generate_postmortem(
        self, incident_id: str, run_id: str | None = None, format: str = "json"
    ) -> dict[str, Any]:
        if self.db.get_incident(incident_id) is None:
            raise ToolError(f"incident not found: {incident_id}")
        try:
            report = postmortem.generate(self.db, incident_id, run_id)
        except KeyError as exc:
            raise ToolError(f"incident not found: {exc}") from exc
        problems = postmortem.verify(report, self.db, incident_id)
        if problems:
            raise ToolError({"detail": "postmortem failed self-check", "problems": problems})
        if format == "md":
            return {"format": "md", "markdown": postmortem.render_markdown(report), "report": report}
        return {"format": "json", "report": report}

    def list_incidents(self, limit: int = 50) -> dict[str, Any]:
        limit = int(limit)
        rows = self.db.list_incidents()[:limit]
        return {
            "count": len(rows),
            "incidents": [
                {
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "service": row.get("service"),
                    "severity": row.get("severity"),
                    "status": row.get("status"),
                    "tenant_id": row.get("tenant_id"),
                }
                for row in rows
            ],
        }

    def handle_rpc(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one JSON-RPC request; return a response dict or None for notifications."""

        if "method" not in message:
            return _rpc_error(message.get("id"), -32600, "Invalid Request")
        method = message["method"]
        req_id = message.get("id", None)
        is_notification = "id" not in message
        params = message.get("params") or {}

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "notifications/initialized":
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                name = params.get("name")
                arguments = params.get("arguments") or {}
                if not name:
                    raise ToolError("tools/call requires name")
                try:
                    result = self.call_tool(str(name), arguments)
                except ToolError as exc:
                    payload = exc.args[0] if exc.args else str(exc)
                    result = {
                        "content": _json_text(payload if isinstance(payload, (dict, list)) else {"error": str(payload)}),
                        "isError": True,
                    }
            else:
                if is_notification:
                    return None
                return _rpc_error(req_id, -32601, f"Method not found: {method}")
        except ToolError as exc:
            if is_notification:
                return None
            return _rpc_error(req_id, -32000, str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            if is_notification:
                return None
            return _rpc_error(req_id, -32603, f"Internal error: {exc}")

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def serve_stdio(server: SignalDeskMcpServer | None = None, *, stdin=None, stdout=None) -> None:
    """Run the MCP server until stdin closes."""

    server = server or SignalDeskMcpServer()
    infile = stdin or sys.stdin
    outfile = stdout or sys.stdout
    for line in infile:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = _rpc_error(None, -32700, "Parse error")
            outfile.write(json.dumps(response, ensure_ascii=False) + "\n")
            outfile.flush()
            continue
        if not isinstance(message, dict):
            response = _rpc_error(None, -32600, "Invalid Request")
            outfile.write(json.dumps(response, ensure_ascii=False) + "\n")
            outfile.flush()
            continue
        response = server.handle_rpc(message)
        if response is not None:
            outfile.write(json.dumps(response, ensure_ascii=False, default=str) + "\n")
            outfile.flush()


def main(argv: list[str] | None = None) -> int:
    """CLI entry: ``python -m app.mcp_server``."""

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["-h"], ["--help"]):
        print(
            "SignalDesk read-only MCP server (stdio JSON-RPC).\n"
            "Usage: python -m app.mcp_server\n"
            f"Database: {settings.db_path}",
            file=sys.stderr,
        )
        return 0
    serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
