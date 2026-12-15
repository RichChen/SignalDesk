"""Apply the locked scale-support rule and compare paired blind predictions."""
import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from experiments.rcaeval.evaluate import rank, read_metrics, supported, window_scores

HERE = Path(__file__).resolve().parent
DEVELOPMENT_KEY = "07d72115da6bc52f"


def without_zero_reference(data):
    columns, rows, width = data
    kept, omitted = [], []
    for index, name in columns:
        reference = [float(row[index]) for row in rows[:width] if row[index]]
        finite = [value for value in reference if math.isfinite(value)]
        if finite and statistics.median(finite) == 0 and statistics.median(abs(v) for v in finite) == 0:
            omitted.append(name)
        else:
            kept.append((index, name))
    return (kept, rows, width), omitted


def evaluate_window(data):
    scores = window_scores(data, "early")
    ranked = rank([scores])
    top = [{"service": service, **scores[service]} for service, _ in ranked[:2]]
    return {"prediction": ranked[0][0] if supported(ranked) else None, "top2": top,
            "rankable_services": len(ranked), "queries": 1}


def predict(directory, key):
    data = read_metrics(directory / "observations" / f"{key}.csv.gz")
    kept, omitted = without_zero_reference(data)
    return {"id": key, "original": evaluate_window(data), "with_scale_check": evaluate_window(kept),
            "omitted_metrics": sorted(omitted), "total_metrics": len(data[0])}


def status(case, method):
    prediction = case[method]["prediction"]
    if prediction is None:
        return "abstained"
    return "correct" if prediction == case["root_cause_service"] else "wrong"


def attach_label(row, label):
    return {**row, **{k: label[k] for k in ("case", "dataset", "fault", "root_cause_service", "raw_sha256")}}


def write_json(path, data):
    encoded = (json.dumps(data, indent=2, allow_nan=False) + "\n").encode("utf8")
    path.write_bytes(encoded)
    return hashlib.sha256(encoded).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--development-dir", type=Path)
    args = parser.parse_args()
    manifest = json.loads((HERE / "cohort.json").read_text(encoding="utf8"))
    blind = [predict(args.directory, key) for key in manifest["cases"]]
    blind_hash = write_json(args.directory / "predictions.json", blind)
    labels = {r["id"]: r for r in json.loads((args.directory / "gold.json").read_text(encoding="utf8"))}
    rows = [attach_label(r, labels[r["id"]]) for r in blind]
    summary = {}
    for method in ("original", "with_scale_check"):
        totals = Counter(status(r, method) for r in rows)
        summary[method] = {s: totals[s] for s in ("correct", "wrong", "abstained")}
        summary[method]["answered"] = len(rows) - totals["abstained"]
        summary[method]["queries"] = sum(r[method]["queries"] for r in rows)
    changes = Counter(f"{status(r, 'original')} -> {status(r, 'with_scale_check')}" for r in rows)
    report = {"protocol": "omit-zero-median-and-zero-mad-v1", "manifest": manifest,
              "predictions_sha256": blind_hash, "summary": summary, "paired_transitions": dict(changes),
              "prediction_changes": sum(r["original"]["prediction"] != r["with_scale_check"]["prediction"] for r in rows),
              "rows": rows}
    if args.development_dir:
        development = predict(args.development_dir, DEVELOPMENT_KEY)
        known = json.loads((args.development_dir / "gold.json").read_text(encoding="utf8"))
        report["development_case"] = attach_label(development, next(r for r in known if r["id"] == DEVELOPMENT_KEY))
    write_json(args.output, report)
    print(json.dumps({"summary": summary, "paired_transitions": changes}, indent=2))


if __name__ == "__main__":
    main()
