"""Compare the existing and direction-aware RCAEval rules on sealed paired predictions."""

import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from app import outcome_context
from experiments.rcaeval.evaluate import read_metrics
from experiments.rcaeval.zero_baseline.evaluate import evaluate_window, without_zero_reference, write_json

HERE = Path(__file__).resolve().parent
DEVELOPMENT_KEY = "12af8c79f223d583"
METHODS = ("current", "matched_budget", "direction_v2")
STATUS = ("correct", "wrong", "abstained")
METRICS = ("error", "workload")


def read_json(path):
    return json.loads(path.read_bytes())


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(data, candidates):
    columns, rows, width = data
    indices = {metric: idx for idx, metric in columns}
    reference_window = rows[:width]
    observed_window = rows[-2 * width:-width]
    readings = []
    for rank, candidate in enumerate(candidates, start=1):
        service = candidate["service"]
        for suffix in METRICS:
            metric = f"{service}_{suffix}"
            reading = {
                "rank": rank, "service": service, "metric": metric, "signal": suffix,
                "window_rows": width, "reference_rows": None, "observed_rows": None,
                "reference": None, "observed": None, "coverage": "missing",
            }
            if metric in indices:
                idx = indices[metric]
                reference = finite_values(reference_window, idx)
                observed = finite_values(observed_window, idx)
                reading.update(
                    reference_rows=len(reference), observed_rows=len(observed),
                    coverage="insufficient",
                )
                if min(len(reference), len(observed)) * 2 >= width:
                    reading.update(
                        reference=statistics.median(reference), observed=statistics.median(observed),
                        coverage="usable",
                    )
            readings.append(reading)
    return readings


def finite_values(window, idx):
    values = (float(row[idx]) for row in window if row[idx])
    return [value for value in values if math.isfinite(value)]


def predict(directory, key):
    source = directory / "observations" / f"{key}.csv.gz"
    data = read_metrics(source)
    kept, _ = without_zero_reference(data)
    current = evaluate_window(kept)
    outcome = {"triggered": False, "decision": None, "readings": []}
    lead = current["prediction"]
    prediction = lead
    if lead is not None:
        first = current["top2"][0]
        arguments = (lead, first["metric"], first["reference"], first["observed"])
        if outcome_context.needs_outcome_check(*arguments):
            readings = measure(data, current["top2"])
            decision = outcome_context.review_decision(
                *arguments, (row for row in readings if row["coverage"] == "usable"),
            )
            outcome.update(triggered=True, decision=decision, readings=readings)
            if decision == "abstain":
                prediction = None
    queries = current["queries"] + int(outcome["triggered"])
    return {
        "id": key, "observations_sha256": checksum(source), "current": current,
        "matched_budget": {"prediction": lead, "queries": queries},
        "direction_v2": {"prediction": prediction, "queries": queries},
        "outcome_check": outcome,
    }


def status(row, method):
    prediction = row[method]["prediction"]
    if prediction is None:
        return "abstained"
    return "correct" if prediction == row["root_cause_service"] else "wrong"


def coverage(rows):
    triggered = [row for row in rows if row["outcome_check"]["triggered"]]
    coverage_by_rank = {}
    for rank in (1, 2):
        counters = {
            signal: dict.fromkeys(("missing", "insufficient", "usable", "rose"), 0)
            for signal in METRICS
        }
        for row in triggered:
            for reading in row["outcome_check"]["readings"]:
                if reading["rank"] != rank:
                    continue
                counts = counters[reading["signal"]]
                counts[reading["coverage"]] += 1
                if reading["coverage"] == "usable" and reading["observed"] > reading["reference"]:
                    counts["rose"] += 1
        coverage_by_rank[str(rank)] = counters
    return {"triggered_cases": len(triggered), "by_candidate_rank": coverage_by_rank}


def score(rows):
    by_method = {}
    for method in METHODS:
        counts = Counter(status(row, method) for row in rows)
        by_method[method] = {
            **{s: counts[s] for s in STATUS},
            "answered": len(rows) - counts["abstained"],
            "coverage": (len(rows) - counts["abstained"]) / len(rows),
            "queries": sum(row[method]["queries"] for row in rows),
        }
    pairs = Counter((status(row, "matched_budget"), status(row, "direction_v2")) for row in rows)
    transitions = {f"{a} -> {b}": pairs[a, b] for a in STATUS for b in STATUS}
    return {
        "summary": by_method, "paired_transitions": transitions,
        "corrected": pairs["wrong", "correct"],
        "introduced_wrong": pairs["correct", "wrong"] + pairs["abstained", "wrong"],
        "wrong_to_abstained": pairs["wrong", "abstained"],
        "correct_to_abstained": pairs["correct", "abstained"],
        "signal_coverage": coverage(rows),
    }


def main(*, here=HERE):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("predict", "score", "development"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.operation == "development":
        row = predict(args.directory, DEVELOPMENT_KEY)
        previous = read_json(HERE.parent / "zero_baseline" / "RESULTS.json")
        case = next(item for item in previous["rows"] if item["id"] == DEVELOPMENT_KEY)
        report = {**row, **{k: case[k] for k in ("case", "root_cause_service", "raw_sha256")}}
        if args.output:
            write_json(args.output, report)
        print(json.dumps(report, indent=2))
        return
    manifest_path = here / "cohort.json"
    protocol_path = here / "PROTOCOL.md"
    manifest = read_json(manifest_path)
    provenance = {
        "manifest": manifest, "manifest_sha256": checksum(manifest_path),
        "protocol_sha256": checksum(protocol_path),
        "outcome_rule_sha256": checksum(Path(outcome_context.__file__)),
    }
    predictions_path = args.directory / "predictions.json"
    seal_path = args.directory / "predictions.sha256"
    if args.operation == "predict":
        if (args.directory / "gold.json").exists():
            raise ValueError("use an observations directory without a local gold.json to seal blind predictions")
        source = read_json(args.directory / "source-manifest.json")
        by_id = {row["id"]: row["csv_gz_sha256"] for row in source["metrics"]}
        if source["cohort"] != manifest or sorted(by_id) != manifest["cases"]:
            raise ValueError("source manifest differs from locked cohort")
        blind = []
        for key in manifest["cases"]:
            row = predict(args.directory, key)
            if row["observations_sha256"] != by_id[key]:
                raise ValueError(f"observations differ from source manifest for {key}")
            blind.append(row)
        blind_hash = write_json(predictions_path, {**provenance, "predictions": blind})
        seal_path.write_text(blind_hash + "\n", encoding="ascii")
        print(f"sealed {len(blind)} predictions with SHA-256 {blind_hash}")
        return
    blind_hash = checksum(predictions_path)
    if seal_path.read_text(encoding="ascii").strip() != blind_hash:
        raise ValueError("predictions differ from seal")
    predictions = read_json(predictions_path)
    if any(predictions[k] != v for k, v in provenance.items()):
        raise ValueError("sealed predictions differ from protocol or cohort")
    expected_ids = manifest["cases"]
    if [row["id"] for row in predictions["predictions"]] != expected_ids:
        raise ValueError("prediction IDs differ from locked cohort")
    labels = read_json(args.directory / "gold.json")
    if sorted(row["id"] for row in labels) != sorted(expected_ids):
        raise ValueError("label IDs differ from locked cohort")
    by_id = {row["id"]: row for row in labels}
    rows = []
    for row in predictions["predictions"]:
        label = by_id[row["id"]]
        if row["observations_sha256"] != label["csv_gz_sha256"]:
            raise ValueError(f"label provenance differs from predictions for {row['id']}")
        rows.append({**row, **label})
    report = score(rows)
    output = args.output or here / "RESULTS.json"
    write_json(output, {**provenance, "predictions_sha256": blind_hash, **report, "rows": rows})
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
