"""Project pinned Parquet recordings into separate metrics and trace inputs for the desk."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

from experiments.rcaeval.candidate_discovery.metrics import metric_ranking
from experiments.rcaeval.span_pair.evaluate import get_windows, read_spans, sha256


def export(metrics, traces, directory):
    ranking = metric_ranking(metrics)[:3]
    seed = ranking[0]["service"]
    windows = get_windows(metrics)
    spans = read_spans(traces)
    selected = set()
    for key, child in spans.items():
        parent_key = (key[0], child[0])
        parent = spans.get(parent_key)
        if parent is None or parent[1] == child[1] or seed not in (parent[1], child[1]):
            continue
        if any(lo * 1_000_000 <= parent[3] < hi * 1_000_000 for lo, hi in windows.values()):
            selected.update((key, parent_key))
    rows = [[trace, span, spans[trace, span][0], spans[trace, span][1], spans[trace, span][3]]
            for trace, span in sorted(selected)]
    metric_hash, trace_hash = sha256(metrics), sha256(traces)
    case = hashlib.sha256(f"{metric_hash}|{trace_hash}".encode("ascii")).hexdigest()[:16]
    encoded = json.dumps(rows, separators=(",", ":")).encode("utf-8")
    metadata = {
        "id": case, "metric_ranking": ranking, "windows": windows,
        "metrics_sha256": metric_hash, "traces_sha256": trace_hash,
        "trace_projection_sha256": hashlib.sha256(encoded).hexdigest(),
    }
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{case}.metrics.json").write_bytes((json.dumps(metadata, indent=2) + "\n").encode())
    (directory / f"{case}.spans.json.gz").write_bytes(gzip.compress(encoded, mtime=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path)
    parser.add_argument("traces", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    export(args.metrics, args.traces, args.directory)
