"""Lock and prepare a blinded RCAEval direction cohort from the pinned public revision."""
import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq

from experiments.rcaeval import prepare as pilot
from experiments.rcaeval.handoff.prepare import STRATA

HERE = Path(__file__).resolve().parent
LOCK = HERE / "cohort.json"
PRIOR_RESULTS = ("PILOT_RESULTS.json", "handoff/RESULTS.json", "zero_baseline/RESULTS.json")
DEVELOPMENT_ID = "07d72115da6bc52f"
SALT = "signaldesk-rcaeval-direction-v1"
SELECTION_COLUMNS = ["dataset", "fault", "case", "has_logs"]
PROVENANCE_FIELDS = ("id", "raw_sha256", "raw_bytes", "csv_gz_sha256", "csv_gz_bytes", "rows", "columns")


def anonymous_id(case):
    return pilot.digest(f"{SALT}|{case}".encode())[:16]


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def write_json(path, data):
    part = path.with_suffix(".part")
    part.write_bytes((json.dumps(data, indent=2, allow_nan=False) + "\n").encode("utf8"))
    part.replace(path)


def select_rows(index):
    excluded = {DEVELOPMENT_ID}
    for relative in PRIOR_RESULTS:
        excluded.update(read_json(HERE.parent / relative)["manifest"]["cases"])
    pool = pq.read_table(index, columns=SELECTION_COLUMNS).to_pylist()
    selected = []
    for dataset, faults in STRATA.items():
        for fault in faults:
            eligible = [row for row in pool if row["dataset"] == dataset and row["fault"] == fault
                        and row["has_logs"] and pilot.opaque_id(row["case"]) not in excluded]
            if len(eligible) < 2:
                print(f"{dataset}/{fault}: {len(eligible)} eligible observations for 2 slots")
            selected.extend(sorted(eligible, key=lambda row: anonymous_id(row["case"]))[:2])
    selected.sort(key=lambda row: anonymous_id(row["case"]))
    ids = [anonymous_id(row["case"]) for row in selected]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("cohort is empty or contains duplicate IDs")
    return selected, {"revision": pilot.REVISION, "index_sha256": pilot.INDEX_SHA256, "cases": ids}


def prepare_metrics(row, directory, make_id=anonymous_id):
    key = make_id(row["case"])
    try:
        record = pilot.prepare_one({**row, "root_cause_service": None}, directory, case_id=key)
    except Exception as exc:
        raise RuntimeError(f"failed to prepare metrics for {key} ({type(exc).__name__})") from None
    return {field: record[field] for field in PROVENANCE_FIELDS}


def expose_gold(directory, index, manifest, expected_prediction_sha256, make_id=anonymous_id):
    predictions = (directory / "predictions.json").read_bytes()
    seal = (directory / "predictions.sha256").read_text(encoding="ascii").strip()
    if seal != expected_prediction_sha256 or pilot.digest(predictions) != seal:
        raise ValueError("prediction checksum differs from the sealed checksum")
    sealed = json.loads(predictions)
    prediction_ids = [row["id"] for row in sealed["predictions"]]
    if sealed["manifest"] != manifest or prediction_ids != manifest["cases"]:
        raise ValueError("sealed predictions differ from the locked cohort")
    source = read_json(directory / "source-manifest.json")
    records = {row["id"]: row for row in source["metrics"]}
    if source["cohort"] != manifest or sorted(records) != manifest["cases"]:
        raise ValueError("source manifest differs from the locked cohort")
    if any(row["observations_sha256"] != records[row["id"]]["csv_gz_sha256"]
           for row in sealed["predictions"]):
        raise ValueError("sealed predictions differ from the prepared observations")
    labels = []
    for row in pq.read_table(index, columns=["dataset", "fault", "case", "root_cause_service"]).to_pylist():
        key = make_id(row["case"])
        if key in records:
            labels.append({**records[key], **row})
    labels.sort(key=lambda row: row["id"])
    if [row["id"] for row in labels] != manifest["cases"]:
        raise ValueError("labels differ from the locked cohort")
    write_json(directory / "gold.json", labels)


def main(*, lock=LOCK, select=select_rows, make_id=anonymous_id):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("lock", "prepare", "gold"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--cached-index", type=Path)
    parser.add_argument("--predictions-sha256")
    args = parser.parse_args()
    directory = args.directory
    directory.mkdir(parents=True, exist_ok=True)
    index = directory / "index.parquet"
    if not index.exists() and args.cached_index:
        shutil.copyfile(args.cached_index, index)
    if pilot.fetch_parquet("cases.parquet", index) != pilot.INDEX_SHA256:
        raise ValueError("unexpected index checksum")
    rows, manifest = select(index)
    if lock.exists() and read_json(lock) != manifest:
        raise ValueError("cohort differs from the lock")
    if args.operation == "lock":
        if not lock.exists():
            write_json(lock, manifest)
        print(f"locked {len(rows)} anonymous observations")
        return
    if not lock.exists():
        raise ValueError("lock the cohort before preparing or scoring observations")
    if args.operation == "gold":
        if not args.predictions_sha256:
            parser.error("gold requires --predictions-sha256 with the sealed prediction checksum")
        expose_gold(directory, index, manifest, args.predictions_sha256, make_id)
        return
    for name in ("raw", "observations"):
        (directory / name).mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as executor:
        metrics = list(executor.map(lambda row: prepare_metrics(row, directory, make_id), rows))
    write_json(directory / "source-manifest.json", {"cohort": manifest, "metrics": metrics})


if __name__ == "__main__":
    main()
