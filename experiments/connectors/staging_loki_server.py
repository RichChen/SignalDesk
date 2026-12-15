from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class StagingResponse:
    status: int = 200
    payload: object = None
    headers: Mapping[str, str] = field(default_factory=dict)
    delay_seconds: float = 0.0


class StagingLokiServer:
    """Local-only Loki-compatible HTTP server for connector staging tests.

    ``behavior`` receives the request number, path, query parameters, and headers
    and returns a deterministic response. The server binds to loopback only and
    is intended to be used as a context manager in tests or replays.
    """

    def __init__(
        self,
        behavior: Callable[[int, str, dict[str, list[str]], Mapping[str, str]], StagingResponse],
    ) -> None:
        self.behavior = behavior
        self.requests: list[dict[str, object]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "StagingLokiServer":
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                request_no = len(owner.requests) + 1
                headers = {key.lower(): value for key, value in self.headers.items()}
                owner.requests.append({"path": parsed.path, "query": params, "headers": headers})
                response = owner.behavior(request_no, parsed.path, params, headers)
                if response.delay_seconds:
                    time.sleep(response.delay_seconds)
                body = json.dumps(response.payload if response.payload is not None else {}).encode()
                self.send_response(response.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for key, value in response.headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("server is not running")
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __exit__(self, *_exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._server = None
        self._thread = None


__all__ = ["StagingLokiServer", "StagingResponse"]

