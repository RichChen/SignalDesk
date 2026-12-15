"""Lock a disjoint cohort from an index, then prepare its anonymized observations."""
import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq

from experiments.rcaeval.handoff.prepare import STRATA
from experiments.rcaeval.prepare import INDEX_SHA256, REVISION, fetch_parquet, opaque_id, prepare_one

HERE = Path(__file__).resolve().parent
LOCK = HERE / "cohort.json"
PRIOR = HERE.parent / "handoff" / "RESULTS.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("lock", "prepare"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--cached-index", type=Path)
    args = parser.parse_args()
    for subdir in ("observations", "raw"):
        (args.directory / subdir).mkdir(parents=True, exist_ok=True)
    index = args.directory / "index.parquet"
    if not index.exists() and args.cached_index:
        shutil.copyfile(args.cached_index, index)
    if fetch_parquet("cases.parquet", index) != INDEX_SHA256:
        raise ValueError("unexpected index checksum")
    # The lock uses strata and anonymous order; no target-service column is loaded.
    pool = pq.read_table(index, columns=["dataset", "fault", "case", "has_logs"]).to_pylist()
    excluded = set(json.loads(PRIOR.read_text(encoding="utf8"))["manifest"]["cases"])
    cases = []
    for dataset, faults in STRATA.items():
        for fault in faults:
            keys = [opaque_id(r["case"]) for r in pool if r["dataset"] == dataset and r["fault"] == fault
                    and r["has_logs"] and opaque_id(r["case"]) not in excluded]
            if not keys:
                raise ValueError(f"empty holdout stratum {dataset} {fault}")
            cases.append(min(keys))
    if len(set(cases)) != 16 or not excluded.isdisjoint(cases):
        raise ValueError("duplicate or previously evaluated holdout case")
    manifest = {"revision": REVISION, "index_sha256": INDEX_SHA256, "cases": sorted(cases)}
    if args.operation == "lock":
        if LOCK.exists() and json.loads(LOCK.read_text(encoding="utf8")) != manifest:
            raise ValueError("existing cohort differs")
        LOCK.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
        print(f"locked {len(cases)} new case IDs")
        return
    if manifest != json.loads(LOCK.read_text(encoding="utf8")):
        raise ValueError("locked cohort differs")
    selected = set(cases)
    rows = [r for r in pq.read_table(index).to_pylist() if opaque_id(r["case"]) in selected]
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda row: prepare_one(row, args.directory), rows))
    (args.directory / "gold.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
