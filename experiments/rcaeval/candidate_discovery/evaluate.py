"""Lock, retrieve, seal, and score bounded candidate discovery on RCAEval."""
import argparse
import json
import shutil
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pyarrow.parquet as pq

from experiments.rcaeval import prepare as pilot
from experiments.rcaeval.candidate_discovery import metrics, rule
from experiments.rcaeval.direction import prepare as direction
from experiments.rcaeval.direction.stress import prepare as stress
from experiments.rcaeval.span_pair import evaluate as spans
from experiments.rcaeval.span_validation import cohort as validation

HERE = Path(__file__).resolve().parent
LOCK = HERE / "cohort.json"
DATASETS = ("RE2-OB", "RE2-TT")
STRATA = ("cpu", "mem", "delay", "loss")
ARMS = ("metric_top2", "metric_top3", "graph_candidates")
EXTRA_TRAVEL_CASE = "re2tt_ts-travel-service_loss_1"
DEVELOPMENT_CASES = (
    "re2ob_checkoutservice_delay_2",
    EXTRA_TRAVEL_CASE,
    "re3ob_emailservice_f2_3",
    "re2ob_productcatalogservice_mem_3",
    "re2tt_ts-travel-service_loss_3",
)
PACKET_FIELDS = (
    "id", "metric_ranking", "seed", *ARMS, "selected_neighbor", "neighbors", "windows", "trace_scan_attempted",
)


def opaque(case):
    return pilot.digest(f"signaldesk-candidate-discovery-v1|{case}".encode())[:16]


def select(index):
    """Match prior cohorts by physical case across each cohort's ID scheme."""
    if spans.sha256(index) != pilot.INDEX_SHA256:
        raise ValueError("case index differs from the pinned revision")
    pool = {row["case"]: row for row in pq.read_table(
        index, columns=["case", "dataset", "fault", "has_traces", "n_traces"]
    ).to_pylist()}
    old_ids = set(stress.DEVELOPMENT_IDS)
    for rel in direction.PRIOR_RESULTS:
        old_ids.update(direction.read_json(HERE.parent / rel)["manifest"]["cases"])
    direction_ids = set(direction.read_json(direction.LOCK)["cases"])
    stress_ids = set(direction.read_json(stress.HERE / "cohort.json")["cases"])
    used = set(DEVELOPMENT_CASES)
    for case in pool:
        if (pilot.opaque_id(case) in old_ids or direction.anonymous_id(case) in direction_ids
                or stress.anonymous_id(case) in stress_ids):
            used.add(case)
    for dataset in DATASETS:
        prior, manifest = validation.select(index, dataset)
        if manifest != direction.read_json(validation.lock_path(dataset)):
            raise ValueError("span validation cohort differs from prior lock")
        used.update(prior.values())

    development = {opaque(case): pool[case] for case in DEVELOPMENT_CASES}
    heldout = {}
    strata = []
    for dataset in DATASETS:
        for fault in STRATA:
            eligible = [case for case, row in pool.items()
                        if case not in used and row["dataset"] == dataset
                        and row["fault"] == fault and row["has_traces"]]
            picked = sorted(eligible, key=opaque)[:2]
            if len(picked) != 2:
                raise ValueError(f"fewer than two eligible cases for {dataset}/{fault}")
            heldout.update((opaque(case), pool[case]) for case in picked)
            strata.append({"dataset": dataset, "fault": fault, "eligible": len(eligible),
                           "cases": [opaque(case) for case in picked]})
    if len(heldout) != 16 or set(heldout) & set(development):
        raise ValueError("invalid or overlapping cohort IDs")
    return development, heldout, {
        "revision": pilot.REVISION, "index_sha256": pilot.INDEX_SHA256,
        "protocol_sha256": spans.sha256(HERE / "PROTOCOL.md"),
        "rule_sha256": spans.sha256(Path(rule.__file__)),
        "metrics_rule_sha256": spans.sha256(Path(metrics.__file__)),
        "development": list(development), "heldout": list(heldout), "heldout_strata": strata,
    }


def prior_cache(case, kind, root):
    """Locate prior downloads by physical case and the historic ID schemes."""
    old = pilot.opaque_id(case)
    mid = direction.anonymous_id(case)
    sid = stress.anonymous_id(case)
    if kind == "traces":
        candidates = [root / "rcaeval-span-pair" / f"{case}.parquet"]
        for system, suffix in (("tt", ""), ("ob", "-ob")):
            val = pilot.digest(f"signaldesk-{system}-span-validation-v1|{case}".encode())[:16]
            candidates.append(root / f"sd-rcaeval-span-validation{suffix}" / "raw" / f"{val}.traces.parquet")
    else:
        candidates = [
            root / directory / "raw" / f"{key}.parquet"
            for directory, key in (
                ("sd-rcaeval-direction-holdout", mid), ("sd-rcaeval-direction-tt-stress", sid),
                ("sd-rcaeval-re2-handoff", old), ("sd-rcaeval-zero-holdout", old),
                ("signald-rcaeval-8b6c06a7", old),
            )
        ]
    return next((source for source in candidates if source.is_file()), None)


def get_recording(directory, cache, key, row, kind):
    case = row["case"]
    target = directory / "raw" / f"{key}.{kind}.parquet"
    if not target.is_file():
        part = target.with_suffix(".part")
        source = prior_cache(case, kind, cache)
        if source:
            shutil.copyfile(source, part)
        else:
            url = f"{pilot.BASE_URL}/{case}/{kind}.parquet"
            for attempt in range(3):
                try:
                    with urlopen(url, timeout=45) as response, part.open("wb") as stream:
                        shutil.copyfileobj(response, stream, length=1024 * 1024)
                    break
                except (URLError, TimeoutError, ConnectionError, OSError):
                    if attempt == 2:
                        raise
                    time.sleep(1 + attempt)
        n_rows = pq.ParquetFile(part).metadata.num_rows
        if kind == "traces" and n_rows != row["n_traces"]:
            raise ValueError(f"trace row count mismatch for {key}")
        part.replace(target)
    return target


def retrieve(directory, cache, cases):
    (directory / "raw").mkdir(exist_ok=True, parents=True)

    def fetch(item):
        key, row = item
        for kind in ("metrics", "traces"):
            if kind == "traces" and not row["has_traces"]:
                continue
            get_recording(directory, cache, key, row, kind)
        print(f"cached {key}", flush=True)

    # Download files with bounded buffers. Analyze trace recordings serially.
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(fetch, cases.items()))


def operator_packet(row):
    packet = {field: row[field] for field in PACKET_FIELDS}
    sources = row["sources"]
    packet["id"] = pilot.digest(
        f'{sources["metrics_sha256"]}|{sources["traces_sha256"]}'.encode()
    )[:16]
    return {"alert": "Service metric anomaly", **packet}


def predict(directory, key, *, has_traces, n_traces):
    raw = directory / "raw"
    metric_path = raw / f"{key}.metrics.parquet"
    trace_path = raw / f"{key}.traces.parquet"
    windows = spans.get_windows(metric_path)
    ranking = metrics.metric_ranking(metric_path)
    attempted = bool(ranking and has_traces)
    trace_rows = 0
    captured = {}
    if attempted:
        trace_rows = pq.ParquetFile(trace_path).metadata.num_rows
        if trace_rows != n_traces:
            raise ValueError(f"trace row count mismatch for {key}")
        captured = spans.read_spans(trace_path)
    discovered = rule.discover((item["service"] for item in ranking), captured, windows)
    return {
        "id": key, "metric_ranking": ranking, **discovered,
        "sources": {"metrics_sha256": spans.sha256(metric_path),
                    "traces_sha256": spans.sha256(trace_path) if attempted else None,
                    "trace_rows_scanned": trace_rows, "valid_unique_spans": len(captured)},
        "queries": {"metric_top2": 1, "metric_top3": 1, "graph_candidates": 1 + int(attempted)},
        "trace_scan_attempted": attempted,
    }


def seal(directory, name, cases, manifest):
    rows = []
    for key, row in cases.items():
        rows.append(predict(directory, key, has_traces=row["has_traces"], n_traces=row["n_traces"]))
        print(f"predicted {key}", flush=True)
    path = directory / f"{name}.predictions.json"
    direction.write_json(path, {"manifest": manifest, "predictions": rows})
    checksum = spans.sha256(path)
    (directory / f"{name}.predictions.sha256").write_text(checksum + "\n", encoding="ascii")
    if name == "development":
        direction.write_json(HERE / "OPERATOR_DEVELOPMENT.json",
                             {"cases": [operator_packet(row) for row in rows]})
    print(f"sealed {name} {checksum}", flush=True)


def read_sealed(directory, name, cases, manifest):
    path = directory / f"{name}.predictions.json"
    checksum = spans.sha256(path)
    if (directory / f"{name}.predictions.sha256").read_text(encoding="ascii").strip() != checksum:
        raise ValueError(f"{name} predictions changed after sealing")
    document = direction.read_json(path)
    rows = document["predictions"]
    if document["manifest"] != manifest or [row["id"] for row in rows] != list(cases):
        raise ValueError(f"{name} predictions differ from locked cohort")
    return checksum, rows


def summarize(rows):
    totals = {}
    for arm in ARMS:
        size_histogram = Counter(len(row[arm]) for row in rows)
        hits = sum(row["root_cause_service"] in row[arm] for row in rows)
        totals[arm] = {
            "covered": hits, "coverage": hits / len(rows), "returned_sizes": dict(sorted(size_histogram.items())),
            "returned_candidates": sum(len(row[arm]) for row in rows),
            "logical_queries": sum(row["queries"][arm] for row in rows),
        }
    transitions = {}
    for baseline in ARMS[:2]:
        changes = {"gained": [], "lost": [], "covered_both": [], "missed_both": []}
        for row in rows:
            gold = row["root_cause_service"]
            pair = gold in row[baseline], gold in row["graph_candidates"]
            tag = {(False, True): "gained", (True, False): "lost",
                   (True, True): "covered_both", (False, False): "missed_both"}[pair]
            changes[tag].append(row["id"])
        transitions[baseline] = {key: {"count": len(ids), "ids": ids} for key, ids in changes.items()}
    return {
        "cases": len(rows), "arms": totals, "graph_vs_baselines": transitions,
        "graph_added_candidate": sum(row["selected_neighbor"] is not None for row in rows),
        "trace_scans": sum(row["trace_scan_attempted"] for row in rows),
        "trace_rows_scanned": sum(row["sources"]["trace_rows_scanned"] for row in rows),
    }


def score(index, directory, name, cases, manifest):
    checksum, rows = read_sealed(directory, name, cases, manifest)
    # Only this scoring operation requests label columns from the index.
    case_filter = [("case", "in", [metadata["case"] for metadata in cases.values()])]
    gold = {row["case"]: row["root_cause_service"]
            for row in pq.read_table(index, columns=["case", "root_cause_service"], filters=case_filter).to_pylist()}
    for row in rows:
        meta = cases[row["id"]]
        label = gold[meta["case"]]
        row.update(dataset=meta["dataset"], fault=meta["fault"], root_cause_service=label,
                   gold_metric_rank=next((i for i, item in enumerate(row["metric_ranking"], 1)
                                          if item["service"] == label), None))
    report = {
        "cohort": name, "manifest": manifest, "predictions_sha256": checksum,
        "summary": summarize(rows), "rows": rows,
    }
    if name == "heldout":
        report["by_dataset"] = {ds: summarize([row for row in rows if row["dataset"] == ds]) for ds in DATASETS}
    else:
        report["previous_four"] = summarize([row for row in rows if row["id"] != opaque(EXTRA_TRAVEL_CASE)])
        report["earlier_travel_repeat"] = summarize([row for row in rows if row["id"] == opaque(EXTRA_TRAVEL_CASE)])
    direction.write_json(HERE / f"RESULTS_{name.upper()}.json", report)
    print(json.dumps(report["summary"], indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("lock", "fetch", "predict", "score"))
    parser.add_argument("index", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--cohort", choices=("development", "heldout"), default="heldout")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()))
    args = parser.parse_args()
    development, heldout, manifest = select(args.index)
    if LOCK.exists() and direction.read_json(LOCK) != manifest:
        raise ValueError("selection, protocol, or rules differ from the existing lock")
    if args.operation == "lock":
        if not LOCK.exists():
            direction.write_json(LOCK, manifest)
        return
    if not LOCK.exists():
        raise ValueError("lock cohort before evaluation")
    cases = development if args.cohort == "development" else heldout
    if args.operation == "fetch":
        retrieve(args.directory, args.cache, cases)
    elif args.operation == "predict":
        seal(args.directory, args.cohort, cases, manifest)
    else:
        score(args.index, args.directory, args.cohort, cases, manifest)


if __name__ == "__main__":
    main()
