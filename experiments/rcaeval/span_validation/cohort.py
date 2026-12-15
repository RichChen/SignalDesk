"""Lock a label-blind Train Ticket span validation cohort."""
import argparse
from pathlib import Path

from experiments.rcaeval.direction import prepare as direction
from experiments.rcaeval.direction.stress import prepare as stress

HERE = Path(__file__).resolve().parent
DATASETS = {"RE2-TT": ("tt", 6), "RE2-OB": ("ob", 4)}
pilot = direction.pilot


def lock_path(dataset):
    return HERE / ("cohort.json" if dataset == "RE2-TT" else "cohort_ob.json")


def select(index, dataset="RE2-TT"):
    system, limit = DATASETS[dataset]
    salt = f"signaldesk-{system}-span-validation-v1"
    if pilot.fetch_parquet("cases.parquet", index) != pilot.INDEX_SHA256:
        raise ValueError("unexpected case index checksum")
    prior = set(stress.DEVELOPMENT_IDS)
    for relative in direction.PRIOR_RESULTS:
        prior.update(direction.read_json(direction.HERE.parent / relative)["manifest"]["cases"])
    main_ids = set(direction.read_json(direction.LOCK)["cases"])
    stress_ids = set(direction.read_json(stress.HERE / "cohort.json")["cases"])
    pool = direction.pq.read_table(index, columns=["dataset", "case", "has_traces"]).to_pylist()
    eligible = [
        row["case"] for row in pool
        if row["dataset"] == dataset and row["has_traces"]
        and pilot.opaque_id(row["case"]) not in prior
        and direction.anonymous_id(row["case"]) not in main_ids
        and stress.anonymous_id(row["case"]) not in stress_ids
    ]
    ranked = sorted((pilot.digest(f"{salt}|{case}".encode()), case) for case in eligible)
    chosen = {digest[:16]: case for digest, case in ranked[:limit]}
    if len(chosen) != limit:
        raise ValueError("insufficient unique cases")
    return chosen, {
        "revision": pilot.REVISION, "index_sha256": pilot.INDEX_SHA256,
        "eligible": len(eligible), "cases": list(chosen),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--dataset", choices=DATASETS, default="RE2-TT")
    args = parser.parse_args()
    _, manifest = select(args.index, args.dataset)
    lock = lock_path(args.dataset)
    if lock.exists() and direction.read_json(lock) != manifest:
        raise ValueError("selection differs from locked cohort")
    direction.write_json(lock, manifest)
    print(manifest)
