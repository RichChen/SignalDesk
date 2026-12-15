"""Prepare locked, opaque metrics and traces from the pinned public revision."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from experiments.rcaeval.direction import prepare as direction
from experiments.rcaeval.span_validation.cohort import DATASETS, lock_path, pilot, select


def prepare(output, index, dataset):
    cases, manifest = select(index, dataset)
    if manifest != direction.read_json(lock_path(dataset)):
        raise ValueError("index selection differs from cohort lock")
    for name in ("raw", "observations"):
        (output / name).mkdir(exist_ok=True, parents=True)

    def fetch(entry):
        key, case = entry
        trace = output / "raw" / f"{key}.traces.parquet"
        metrics = direction.prepare_metrics({"case": case, "dataset": dataset, "fault": None},
                                            output, make_id=lambda _: key)
        trace_sha256 = pilot.fetch_parquet(f"{case}/traces.parquet", trace)
        return {**metrics, "trace_sha256": trace_sha256}

    with ThreadPoolExecutor(max_workers=6) as executor:
        retrieved = list(executor.map(fetch, cases.items()))
    direction.write_json(output / "source-manifest.json", {"cohort": manifest, "sources": retrieved})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dataset", choices=DATASETS, default="RE2-TT")
    args = parser.parse_args()
    prepare(args.output, args.index, args.dataset)
