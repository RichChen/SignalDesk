"""Build anonymous metric and log files for the held-out handoff check."""
import argparse
import csv
import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq

from experiments.rcaeval.prepare import INDEX_SHA256, REVISION, fetch_parquet, opaque_id, prepare_one

STRATA = {
    "RE2-OB": ("cpu", "mem", "delay", "loss"), "RE2-TT": ("cpu", "mem", "delay", "loss"),
    "RE3-OB": ("f1", "f2", "f3", "f4"), "RE3-TT": ("f1", "f2", "f3", "f4"),
}
# Store counts, not raw messages. "error":null and debug field names alone are not error events.
ERROR = re.compile(r"""\b(exception|panic|fatal|timeout|timed out|failed|failure|refused)\b|(?:^|\s)ERROR(?:\s|:)|"(?:level|severity)"\s*:\s*"(?:error|fatal|panic)"|\b5\d\d\s+(?:internal server error|bad gateway|service unavailable)\b""", re.I)


def select_cases(rows):
    picks = []
    for dataset, faults in STRATA.items():
        for fault in faults:
            eligible = [r for r in rows if (r["dataset"], r["fault"]) == (dataset, fault) and r["has_logs"]]
            picks.append(min(eligible, key=lambda r: opaque_id(r["case"])))
    return sorted(picks, key=lambda r: opaque_id(r["case"]))


def prepare_case(row, output):
    record = prepare_one(row, output)
    key = record["id"]
    raw = output / "raw" / f"{key}.logs.parquet"
    record["log_sha256"] = fetch_parquet(f"{row['case']}/logs.parquet", raw)
    counts = {}
    pf = pq.ParquetFile(raw)
    for batch in pf.iter_batches(columns=["timestamp", "container_name", "message"], batch_size=4096):
        for ts, container, msg in zip(*(c.to_pylist() for c in batch.columns)):
            if ts is None or not container:
                continue
            seconds = float(ts)
            while seconds >= 1e11:
                seconds /= 1000
            key2 = (int(seconds), str(container))
            count = counts.setdefault(key2, [0, 0])
            count[0] += 1
            count[1] += bool(ERROR.search(str(msg or "")))
    with gzip.open(output / "observations" / f"{key}.logs.csv.gz", "wt", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(["time", "service", "lines", "error_lines"])
        for (ts, service), (n, err) in sorted(counts.items()):
            writer.writerow([ts, service, n, err])
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    for folder in ["raw", "observations"]:
        (output / folder).mkdir(parents=True, exist_ok=True)
    index = output / "index.parquet"
    if fetch_parquet("cases.parquet", index) != INDEX_SHA256:
        raise ValueError("index checksum mismatch")
    rows = select_cases(pq.read_table(index).to_pylist())
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda r: prepare_case(r, output), rows))
    manifest = {"revision": REVISION, "index_sha256": INDEX_SHA256, "cases": [r["id"] for r in records]}
    for name, data in [("manifest.json", manifest), ("gold.json", records)]:
        (output / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()

