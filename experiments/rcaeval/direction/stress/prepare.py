"""Lock the system-targeted Train Ticket stress cohort and prepare its anonymous metrics."""
from pathlib import Path

from experiments.rcaeval.direction import prepare as direction

HERE = Path(__file__).resolve().parent
SALT = "signaldsk-tt-direction-stress-v1"
LIMIT = 24
DEVELOPMENT_IDS = {direction.DEVELOPMENT_ID, "12af8c79f223d583"}


def salted_hash(case):
    return direction.pilot.digest(f"{SALT}|{case}".encode())


def anonymous_id(case):
    return salted_hash(case)[:16]


def select_rows(index):
    prior_ids = set(DEVELOPMENT_IDS)
    for relative in direction.PRIOR_RESULTS:
        previous = direction.read_json(direction.HERE.parent / relative)
        prior_ids.update(previous["manifest"]["cases"])
    main_ids = set(direction.read_json(direction.LOCK)["cases"])
    pool = direction.pq.read_table(index, columns=["dataset", "fault", "case"]).to_pylist()
    eligible = [row for row in pool if row["dataset"] == "RE2-TT"
                and direction.pilot.opaque_id(row["case"]) not in prior_ids
                and direction.anonymous_id(row["case"]) not in main_ids]
    selected = sorted(eligible, key=lambda row: salted_hash(row["case"]))[:LIMIT]
    ids = [anonymous_id(row["case"]) for row in selected]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("stress cohort is empty or contains duplicate IDs")
    manifest = {"revision": direction.pilot.REVISION, "index_sha256": direction.pilot.INDEX_SHA256, "cases": ids}
    return selected, manifest


if __name__ == "__main__":
    direction.main(lock=HERE / "cohort.json", select=select_rows, make_id=anonymous_id)
