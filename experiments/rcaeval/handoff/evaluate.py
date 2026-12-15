"""Compare two equally budgeted follow-ups for ambiguous candidate services."""
import argparse
import csv
import gzip
import json
import statistics
import time
from pathlib import Path

from experiments.rcaeval.evaluate import rank, read_metrics, supported, window_scores

ARMS = ("first_metrics", "extra_metrics", "candidate_logs")


def top_two(ranking):
    return [{"service": name, "score": round(score, 4)} for name, score in ranking[:2]]


def metric_windows(path):
    # The pilot reader sorts by the time column. Locate it by header for log alignment too.
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        column = next(csv.reader(stream)).index("time")
    data = read_metrics(path)
    _, rows, width = data
    periods = ((float(rows[0][column]), float(rows[width-1][column])),
               (float(rows[-width][column]), float(rows[-1][column])))
    return data, periods


def inspect_logs(path, periods, services):
    counts = {s: {"ref": [0, 0], "late": [0, 0]} for s in services}
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            service = row["service"]
            if service not in counts:
                continue
            ts = int(row["time"])
            for tag, (start, end) in zip(("ref", "late"), periods):
                if start <= ts <= end:
                    pair = counts[service][tag]
                    pair[0] += int(row["lines"])
                    pair[1] += int(row["error_lines"])
    return counts


def resolve_with_logs(counts):
    if len(counts) < 2:
        return None, "fewer_than_two_metric_candidates"
    deltas = []
    for service, windows in counts.items():
        base_n, base_bad = windows["ref"]
        late_n, late_bad = windows["late"]
        if min(base_n, late_n) < 5:
            return None, "insufficient_candidate_log_coverage"
        increase = late_bad / late_n - base_bad / base_n
        deltas.append((increase, service, late_bad))
    deltas.sort(reverse=True)
    (best, service, n_errors), (second, _, _) = deltas
    if n_errors < 3 or best < .05 or best < 2 * max(0, second):
        return None, "no_separating_error_rate_increase"
    return service, "candidate_log_error_rate_increase"


def assess(key, observations):
    data, periods = metric_windows(observations / f"{key}.csv.gz")
    start = time.perf_counter()
    early = window_scores(data, "early")
    early_rank = rank([early])
    first_ms = (time.perf_counter() - start) * 1000
    initial = early_rank[0][0] if supported(early_rank) else None
    outcome = {"prediction": initial, "queries": 1, "reason": "metric_margin" if initial else "low_metric_margin",
               "compute_ms": round(first_ms, 2)}
    results = {arm: dict(outcome) for arm in ARMS}
    first_two = top_two(early_rank)
    for entry in first_two:
        metric = early[entry["service"]]
        entry.update(metric=metric["metric"], reference=metric["reference"], observed=metric["observed"])
    row = {"id": key, "initial_top2": first_two, "arms": results}
    if initial is not None:
        return row

    extra_start = time.perf_counter()
    later = rank([early, window_scores(data, "late")])
    later_supported = supported(later)
    results["extra_metrics"] = {
        "prediction": later[0][0] if later_supported else None, "queries": 2,
        "reason": "two_window_margin" if later_supported else "low_two_window_margin",
        "compute_ms": round(first_ms + (time.perf_counter() - extra_start) * 1000, 2),
    }
    log_start = time.perf_counter()
    counts = inspect_logs(observations / f"{key}.logs.csv.gz", periods, [s for s, _ in early_rank[:2]])
    prediction, reason = resolve_with_logs(counts)
    results["candidate_logs"] = {"prediction": prediction, "reason": reason, "queries": 2,
                                  "compute_ms": round(first_ms + (time.perf_counter() - log_start) * 1000, 2)}
    row.update(two_window_top2=top_two(later), candidate_log_counts=counts, log_windows=periods)
    return row


def score(dataset):
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf8"))
    rows = [assess(k, dataset / "observations") for k in manifest["cases"]]
    # Scoring is the only stage opening case labels. No tuning pass follows.
    labels = {r["id"]: r for r in json.loads((dataset / "gold.json").read_text(encoding="utf8"))}
    for r in rows:
        label = labels[r["id"]]
        r.update(service=label["root_cause_service"], case=label["case"], dataset=label["dataset"], fault=label["fault"],
                 metric_sha256=label["raw_sha256"], log_sha256=label["log_sha256"])
    summary = {}
    for arm in ARMS:
        correct = sum(r["service"] == r["arms"][arm]["prediction"] for r in rows)
        answered = sum(r["arms"][arm]["prediction"] is not None for r in rows)
        results = [r["arms"][arm] for r in rows]
        summary[arm] = {"n": len(rows), "correct": correct, "wrong": answered-correct,
                        "abstained": len(rows)-answered, "queries": sum(r["queries"] for r in results),
                        "median_compute_ms": statistics.median(r["compute_ms"] for r in results)}
    return {"protocol": "candidate-error-rate-v1", "manifest": manifest, "summary": summary, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = score(args.dataset)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8")
    print(json.dumps(result["summary"], indent=2))

