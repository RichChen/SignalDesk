"""Recheck two candidate services in the captured traces of the V2 development case."""
import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq


EXPECTED_SHA256 = "c7e4595112787eb811fca63687b69ddef0f5eb2da2c882bcb8bbb6d32feb9643"
WINDOWS = {"reference": (1706043874, 1706044234), "observed": (1706044595, 1706044955)}
ROUTES = {
    "ts-preserve-service": "POST /api/v1/preserveservice/preserve",
    "ts-preserve-other-service": "POST /api/v1/preserveotherservice/preserveOther",
}


def audit(path: Path) -> dict:
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != EXPECTED_SHA256:
            raise ValueError("Trace file differs from the pinned development recording")
    spans = {(name, service): {"rows": 0, "with_status": 0, "traces": set(), "route_traces": set()}
             for name in WINDOWS for service in ROUTES}
    trace_file = pq.ParquetFile(path)
    columns = ["startTimeMillis", "serviceName", "operationName", "traceID", "statusCode"]
    for batch in trace_file.iter_batches(columns=columns, batch_size=8192):
        for ms, service, operation, trace_id, status in zip(*(c.to_pylist() for c in batch.columns)):
            if ms is None or service not in ROUTES:
                continue
            for name, (start, stop) in WINDOWS.items():
                if start * 1000 <= ms < stop * 1000:
                    counts = spans[name, service]
                    counts["rows"] += 1
                    counts["with_status"] += status is not None
                    if trace_id:
                        counts["traces"].add(trace_id)
                        if operation == ROUTES[service]:
                            counts["route_traces"].add(trace_id)
                    break
    windows = {}
    for name, bounds in WINDOWS.items():
        services = {}
        for service, route in ROUTES.items():
            counts = spans[name, service]
            services[service] = {
                "operation": route, "candidate_spans": counts["rows"],
                "spans_with_status_code": counts["with_status"],
                "captured_trace_ids_on_this_route": len(counts["route_traces"]),
            }
        shared = set.intersection(*(spans[name, service]["traces"] for service in ROUTES))
        windows[name] = {"unix_seconds_start_inclusive_stop_exclusive": bounds,
                         "services": services, "captured_trace_ids_with_both_services": len(shared)}
    return {"case_id": "12af8c79f223d583", "source_sha256": EXPECTED_SHA256,
            "file_rows": trace_file.metadata.num_rows, "windows": windows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace_parquet", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.trace_parquet), indent=2))
