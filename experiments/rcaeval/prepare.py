"""Prepare 24 blinded RCAEval metrics cases from the pinned public Parquet dataset."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pyarrow.parquet as pq

REVISION = "8b6c06a7a15bcecdbf70b611a13b789c5925dc17"
INDEX_SHA256 = "ec0008c90d0c97076bc98370ac824c3c5a49be95d00bd6d6044ea8061861d271"
BASE_URL = f"https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/{REVISION}"
SALT = "signaldesk-rcaeval-pilot-v1"
DATASETS = ("RE1-OB", "RE1-SS", "RE1-TT")
FAULTS = ("cpu", "mem", "delay", "loss")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def opaque_id(case):
    return digest(f"{SALT}|{case}".encode())[:16]


def fetch_parquet(name, target):
    if target.is_file():
        data = target.read_bytes()
    else:
        for attempt in range(3):
            try:
                with urlopen(f"{BASE_URL}/{name}", timeout=40) as response:
                    data = response.read()
                break
            except (URLError, TimeoutError, ConnectionError):
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
    if data[:4] != b"PAR1" or data[-4:] != b"PAR1":
        raise ValueError(f"unexpected file type for {name}")
    if not target.is_file():
        target.write_bytes(data)
    return digest(data)


def select(rows):
    selected = []
    for dataset in DATASETS:
        for fault in FAULTS:
            pool = [r for r in rows if r["dataset"] == dataset and r["fault"] == fault]
            services = set()
            for row in sorted(pool, key=lambda r: opaque_id(r["case"])):
                if row["root_cause_service"] not in services:
                    selected.append(row)
                    services.add(row["root_cause_service"])
                if len(services) == 2:
                    break
            if len(services) != 2:
                raise ValueError(f"too few services in {dataset}/{fault}")
    return sorted(selected, key=lambda r: opaque_id(r["case"]))


def prepare_one(row, directory, *, case_id=None):
    case = row["case"]
    if case_id is None:
        case_id = opaque_id(case)
    raw = directory / "raw" / f"{case_id}.parquet"
    source_sha = fetch_parquet(f"{case}/metrics.parquet", raw)
    table = pq.ParquetFile(raw).read()
    columns = list(table.column_names)
    if len(set(columns)) != len(columns) or "time" not in columns:
        raise ValueError(f"invalid metrics columns in {case}")
    path = directory / "observations" / f"{case_id}.csv.gz"
    part = path.with_suffix(".part")
    with part.open("wb") as output:
        with gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding="utf8", newline="") as textout:
                writer = csv.writer(textout, lineterminator="\n")
                writer.writerow(columns)
                for batch in table.to_batches(max_chunksize=300):
                    vectors = [column.to_pylist() for column in batch.columns]
                    writer.writerows(zip(*vectors))
    os.replace(part, path)
    print(f"{case_id}: {table.num_rows}x{table.num_columns} {raw.stat().st_size} bytes", flush=True)
    return {
        "id": case_id, "dataset": row["dataset"], "case": case,
        "fault": row["fault"], "root_cause_service": row["root_cause_service"],
        "raw_sha256": source_sha, "raw_bytes": raw.stat().st_size,
        "csv_gz_sha256": digest(path.read_bytes()), "csv_gz_bytes": path.stat().st_size,
        "rows": table.num_rows, "columns": table.num_columns,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(tempfile.gettempdir()) / "signald-rcaeval-8b6c06a7")
    args = parser.parse_args()
    out = args.output
    for folder in ["raw", "observations"]:
        (out / folder).mkdir(parents=True, exist_ok=True)
    index = out / "cases.parquet"
    index_sha = fetch_parquet("cases.parquet", index)
    if index_sha != INDEX_SHA256:
        raise ValueError("case index checksum mismatch")
    rows = select(pq.ParquetFile(index).read().to_pylist())
    with ThreadPoolExecutor(max_workers=3) as pool:
        records = list(pool.map(lambda r: prepare_one(r, out), rows))
    pinned = json.loads(Path(__file__).with_name("source_sha256.json").read_text(encoding="utf8"))
    if {r["case"]: r["raw_sha256"] for r in records} != pinned:
        raise ValueError("selected cases or source Parquet checksums changed")
    manifest = {"revision": REVISION, "index_sha256": index_sha, "cases": [r["id"] for r in records]}
    for name, payload in [("gold.json", records), ("manifest.json", manifest)]:
        (out / name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf8")
    print(f"prepared {len(records)} cases in {out}")


if __name__ == "__main__":
    main()
