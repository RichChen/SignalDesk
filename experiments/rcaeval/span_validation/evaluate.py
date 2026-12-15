"""Seal and score a paired comparison of metrics with a same-request status check."""
import argparse
from collections import Counter
from pathlib import Path

from experiments.rcaeval.direction import evaluate as direction
from experiments.rcaeval.direction.prepare import pq, write_json
from experiments.rcaeval.span_pair.evaluate import analyze, get_windows, sha256
from experiments.rcaeval.span_validation.cohort import DATASETS, HERE, lock_path, select


def request_outcome(status):
    # Ambiguous numeric codes and default/unset status give no evidence.
    if str(status).upper() in {"OK", "STATUS_CODE_OK"}:
        return False
    if str(status).upper() in {"ERROR", "STATUS_CODE_ERROR"}:
        return True
    return None


def summarize(path, windows, services):
    results = {}
    trace = pq.ParquetFile(path)
    requests = {window: {service: {} for service in services} for window in windows}
    raw_statuses = {window: Counter() for window in windows}
    for batch in trace.iter_batches(columns=["startTimeMillis", "traceID", "serviceName", "statusCode"]):
        for ms, trace_id, service, status in zip(*(column.to_pylist() for column in batch.columns)):
            if ms is None or not trace_id or service not in services:
                continue
            for window, (start, stop) in windows.items():
                if start <= ms / 1000 < stop:
                    outcomes = requests[window][service].setdefault(trace_id, set())
                    raw_statuses[window][str(status)] += 1
                    outcome = request_outcome(status)
                    if outcome is not None:
                        outcomes.add(outcome)
    for window, service_requests in requests.items():
        shared = set.intersection(*(set(mapping) for mapping in service_requests.values()))
        comparable = [key for key in shared if all(len(mapping[key]) == 1
                                                    for mapping in service_requests.values())]
        results[window] = {
            "captured_request_counts": {service: len(mapping) for service, mapping in service_requests.items()},
            "shared_requests": len(shared),
            "shared_comparable_requests": len(comparable),
            "captured_status_counts": dict(raw_statuses[window]),
            "failures": {service: sum(True in mapping[key] for key in comparable)
                         for service, mapping in service_requests.items()},
        }
    return results


def predict(output, source):
    key = source["id"]
    metrics = output / "raw" / f"{key}.parquet"
    if sha256(metrics) != source["raw_sha256"]:
        raise ValueError("raw metrics differ from source manifest")
    trace = output / "raw" / f"{key}.traces.parquet"
    if sha256(trace) != source["trace_sha256"]:
        raise ValueError("trace data differs from source manifest")
    current = direction.predict(output, key)
    if current["observations_sha256"] != source["csv_gz_sha256"]:
        raise ValueError("metric observations differ from source manifest")
    baseline = current["matched_budget"]["prediction"]
    services = [candidate["service"] for candidate in current["current"]["top2"]]
    windows = get_windows(metrics)
    evidence = summarize(trace, windows, services) if len(services) == 2 else None
    hint = None
    if evidence is None:
        decision = "candidate_pair_unavailable"
    else:
        ref, obs = evidence["reference"], evidence["observed"]
        n_ref, n_obs = ref["shared_comparable_requests"], obs["shared_comparable_requests"]
        if min(n_ref, n_obs) < 10:
            decision = "insufficient_outcome_coverage"
        else:
            # Integer comparison for an inclusive 10 percentage point threshold.
            rising = [s for s in services
                      if 10 * (obs["failures"][s] * n_ref - ref["failures"][s] * n_obs) >= n_ref * n_obs]
            hint = rising[0] if len(rising) == 1 else None
            decision = "one_sided_rise" if hint else "ambiguous_or_no_rise"
    timing = analyze(trace, windows, services) if len(services) == 2 else None
    if timing is not None:
        direct = {f"{services[0]}->{services[1]}", f"{services[1]}->{services[0]}"}
        for window in timing.values():
            window["candidate_pair_edges"] = {edge: row for edge, row in window["edges"].items()
                                              if edge in direct}
            del window["edges"]
    return {
        "id": key, "sources": source, "metric_baseline": baseline,
        "candidates": services, "windows": windows, "evidence": evidence,
        "timing_coverage": timing,
        "decision": decision, "trace_hint": hint,
        "with_trace": None if hint and hint != baseline else baseline,
    }


def status(prediction, label):
    if prediction is None:
        return "abstained"
    return "correct" if prediction == label else "wrong"


def run(index, output, dataset):
    cases, manifest = select(index, dataset)
    source = direction.read_json(output / "source-manifest.json")
    if source["cohort"] != manifest or manifest != direction.read_json(lock_path(dataset)):
        raise ValueError("source selection differs from lock")
    if [row["id"] for row in source["sources"]] != list(cases):
        raise ValueError("prepared source IDs differ from lock")
    predictions = [predict(output, row) for row in source["sources"]]
    path = output / "predictions.json"
    write_json(path, {"manifest": manifest, "predictions": predictions})
    seal = direction.checksum(path)
    (output / "predictions.sha256").write_text(seal + "\n", encoding="ascii")
    # Label access starts only after the predictions and checksum are persisted.
    gold = {row["case"]: row["root_cause_service"]
            for row in pq.read_table(index, columns=["case", "root_cause_service"]).to_pylist()}
    if direction.checksum(path) != seal:
        raise ValueError("sealed predictions changed")
    pairs = Counter()
    for row in predictions:
        label = gold[cases[row["id"]]]
        row["root_cause_service"] = label
        pairs[status(row["metric_baseline"], label), status(row["with_trace"], label)] += 1
    statuses = ("correct", "wrong", "abstained")
    result = {
        "dataset": dataset, "manifest": manifest, "prediction_sha256": seal,
        "metric_baseline": {s: sum(pairs[s, other] for other in statuses) for s in statuses},
        "with_trace": {s: sum(pairs[other, s] for other in statuses) for s in statuses},
        "paired_transitions": {f"{a} -> {b}": count for (a, b), count in pairs.items()},
        "trace_decisions": dict(Counter(row["decision"] for row in predictions)),
        "cases": predictions,
    }
    write_json(HERE / ("RESULTS.json" if dataset == "RE2-TT" else "RESULTS_OB.json"), result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dataset", choices=DATASETS, default="RE2-TT")
    args = parser.parse_args()
    run(args.index, args.output, args.dataset)

