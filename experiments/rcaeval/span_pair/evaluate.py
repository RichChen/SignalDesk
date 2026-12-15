"""Audit captured child overlap for the two mirrored RCAEval misclassifications."""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from experiments.rcaeval.prepare import BASE_URL, INDEX_SHA256, REVISION, fetch_parquet

HERE = Path(__file__).resolve().parent
DIRECTION = HERE.parent / "direction" / "RESULTS.json"
MIRRORS = ("re3ob_emailservice_f2_3", "re2ob_checkoutservice_delay_2")
SERVICES = ("checkoutservice", "emailservice")
TRACE_SHA256 = {
    MIRRORS[0]: "3e1089657f70fe17c3265d3a4494d667ec2367a44a80c685811da021536ded81",
    MIRRORS[1]: "7280e269cfc28daa5bc6e44b184ec430996295dd203f55fc2d8fabfff289c02c",
}
COLUMNS = (
    "traceID", "spanID", "parentSpanID", "serviceName",
    "operationName", "startTime", "startTimeMillis", "duration", "statusCode",
)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def p90(values):
    sorted_values = sorted(values)
    return sorted_values[math.ceil(0.9 * len(sorted_values)) - 1] if sorted_values else None


def union_length(intervals):
    total = 0
    right = None
    for low, high in sorted(intervals):
        total += high - low if right is None else max(0, high - max(low, right))
        right = high if right is None else max(right, high)
    return total


def read_spans(path):
    spans = {}
    duplicate_keys = set()
    for batch in pq.ParquetFile(path).iter_batches(columns=COLUMNS):
        for trace, span, parent, service, operation, start, millis, duration, status in zip(
            *(column.to_pylist() for column in batch.columns)
        ):
            if not trace or not span or not service or start is None or duration is None or duration < 0:
                continue
            if millis is not None and abs(start // 1000 - millis) > 1:
                raise ValueError("startTime and startTimeMillis disagree")
            key = trace, span
            record = parent, service, operation, start, start + duration, status
            if key in spans and spans[key] != record:
                duplicate_keys.add(key)
            spans[key] = record
    for key in duplicate_keys:
        del spans[key]
    return spans


def summarize(rows):
    return {
        "spans": len(rows),
        "trace_ids": len({row[0] for row in rows}),
        "linked_parent_spans": sum(row[4] for row in rows),
        "spans_with_status_code": sum(row[5] is not None for row in rows),
        "status_codes": dict(sorted(Counter(str(row[5]) for row in rows if row[5] is not None).items())),
        "spans_with_parent_id": sum(row[6] for row in rows),
        "spans_with_missing_parent": sum(row[7] for row in rows),
        "duration_p90_us": p90(row[1] for row in rows),
        "exclusive_p90_us": p90(row[2] for row in rows),
        "child_overlap_p90_us": p90(row[3] for row in rows),
    }


def summarize_edge(rows):
    return {
        "links": sum(row[1] for row in rows),
        "parent_spans": len(rows),
        "trace_ids": len({row[0] for row in rows}),
        "overlap_p90_us": p90(row[2] for row in rows),
    }


def analyze(trace_path, windows, services):
    spans = read_spans(trace_path)
    services = tuple(services)
    children = defaultdict(list)
    for (trace, span), record in spans.items():
        parent, *_ = record
        if parent and parent != span and (trace, parent) in spans:
            children[trace, parent].append(record)

    measurements = defaultdict(list)
    edges = defaultdict(list)
    for (trace, span), (parent, service, operation, start, end, status) in spans.items():
        if service not in services:
            continue
        for name, (low, high) in windows.items():
            if not low * 1_000_000 <= start < high * 1_000_000:
                continue
            all_intervals = []
            by_service = defaultdict(list)
            direct_children = children[trace, span]
            for _, target, _, child_start, child_end, _ in direct_children:
                left, right = max(start, child_start), min(end, child_end)
                if left < right:
                    all_intervals.append((left, right))
                    by_service[target].append((left, right))
            wait = union_length(all_intervals)
            measurements[name, service].append((
                trace, end - start, end - start - wait, wait, bool(all_intervals),
                status, bool(parent), bool(parent) and (trace, parent) not in spans,
                operation,
            ))
            for target, intervals in by_service.items():
                if service != target:
                    edges[name, service, target].append((trace, len(intervals), union_length(intervals), operation))
            break

    output = {}
    for name, (low, high) in windows.items():
        window = {"start_unix_s": low, "stop_unix_s": high, "services": {}, "edges": {}}
        for service in services:
            rows = measurements[name, service]
            operations = defaultdict(list)
            for row in rows:
                operations[row[-1] or "(missing)"].append(row)
            window["services"][service] = {
                **summarize(rows), "operations": {key: summarize(value) for key, value in sorted(operations.items())},
            }
        window["captured_trace_ids_with_all_services"] = len(set.intersection(*(
            {row[0] for row in measurements[name, service]} for service in services
        ))) if services else 0
        for (phase, caller, callee), rows in sorted(edges.items()):
            if phase == name:
                operations = defaultdict(list)
                for row in rows:
                    operations[row[3] or "(missing)"].append(row)
                window["edges"][f"{caller}->{callee}"] = {
                    **summarize_edge(rows),
                    "caller_operations": {
                        operation: {
                            **summarize_edge(values),
                            "eligible_parent_spans": window["services"][caller]["operations"][operation]["spans"],
                        }
                        for operation, values in sorted(operations.items())
                    },
                }
        output[name] = window
    return output


def get_windows(metric_path):
    timestamps = sorted(pq.read_table(metric_path, columns=["time"])["time"].to_pylist())
    width = len(timestamps) // 4
    if width < 4 or len(set(timestamps)) != len(timestamps):
        raise ValueError("insufficient or non-unique metric timestamps")
    return {
        "reference": (timestamps[0], timestamps[width]),
        "observed": (timestamps[-2 * width], timestamps[-width]),
    }


def run(direction_dir, trace_dir, *, download=False):
    direction = json.loads(DIRECTION.read_text(encoding="utf8"))
    cases = {row["case"]: row for row in direction["rows"] if row["case"] in MIRRORS}
    if set(cases) != set(MIRRORS):
        raise ValueError("direction results differ from the selected mirror pair")
    index = direction_dir / "index.parquet"
    if sha256(index) != INDEX_SHA256:
        raise ValueError("index SHA-256 does not match the pinned revision")
    index_rows = {
        row["case"]: row for row in pq.read_table(index, columns=["case", "n_traces"]).to_pylist()
        if row["case"] in cases
    }
    results = []
    for case in MIRRORS:
        row = cases[case]
        trace_path = trace_dir / f"{case}.parquet"
        if download:
            fetch_parquet(f"{case}/traces.parquet", trace_path)
        trace_sha = sha256(trace_path)
        if trace_sha != TRACE_SHA256[case]:
            raise ValueError(f"trace SHA-256 does not match the pinned recording for {case}")
        metrics = direction_dir / "raw" / f"{row['id']}.parquet"
        if sha256(metrics) != row["raw_sha256"]:
            raise ValueError(f"metrics SHA-256 does not match direction results for {case}")
        trace_rows = pq.ParquetFile(trace_path).metadata.num_rows
        if trace_rows != index_rows[case]["n_traces"]:
            raise ValueError(f"trace row count does not match the pinned index for {case}")
        results.append({
            "id": row["id"], "case": case, "baseline_prediction": row["current"]["prediction"],
            "baseline_top2": [candidate["service"] for candidate in row["current"]["top2"]],
            "gold_service": row["root_cause_service"],
            "source": {
                "url": f"{BASE_URL}/{case}/traces.parquet", "sha256": trace_sha,
                "rows": trace_rows, "bytes": trace_path.stat().st_size,
                "metrics_sha256": row["raw_sha256"],
            },
            "windows": analyze(trace_path, get_windows(metrics), SERVICES),
        })
    return {
        "revision": REVISION, "index_sha256": INDEX_SHA256, "direction_results_sha256": sha256(DIRECTION),
        "cohort": "retrospective gold-informed mirror pair",
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction_dir", type=Path)
    parser.add_argument("trace_dir", type=Path)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output", type=Path, default=HERE / "RESULTS.json")
    args = parser.parse_args()
    if args.download:
        args.trace_dir.mkdir(parents=True, exist_ok=True)
    result = run(args.direction_dir, args.trace_dir, download=args.download)
    args.output.write_bytes((json.dumps(result, indent=2, allow_nan=False) + "\n").encode("utf8"))


if __name__ == "__main__":
    main()
