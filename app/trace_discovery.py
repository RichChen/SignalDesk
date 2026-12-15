"""On-demand trace lookups registered by the local, single-process handoff demo."""

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Lock
from typing import Any


@dataclass
class _Lookup:
    load: Callable[[], dict[str, Any]]
    result: Future[dict[str, Any]] | None = None


class TraceDiscoveryRegistry:
    def __init__(self):
        self._runs: dict[tuple[str, str], _Lookup] = {}
        self._lock = Lock()

    def register(self, run_id: str, incident_id: str, loader: Callable[[], dict[str, Any]]) -> None:
        key = (run_id, incident_id)
        with self._lock:
            if key in self._runs:
                raise ValueError("Trace discovery already registered for this run")
            self._runs[key] = _Lookup(loader)

    def handoff_fields(self, run_id: str, incident_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._runs.get((run_id, incident_id))
            if entry is None:
                return {}
            fields: dict[str, Any] = {"trace_discovery_available": True}
            if entry.result is not None and entry.result.done() and entry.result.exception() is None:
                fields["trace_discovery_result"] = entry.result.result()
            return fields

    def resolve(self, run_id: str, incident_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._runs.get((run_id, incident_id))
            if entry is None:
                return None
            result = entry.result
            first_request = result is None
            if result is None:
                result = entry.result = Future()
        if first_request:
            try:
                packet = entry.load()
                result.set_result({"run_id": run_id, "incident_id": incident_id, "discovery": packet})
            except Exception as error:
                with self._lock:
                    result.set_exception(error)
                    entry.result = None
        return result.result()
