"""Evaluate bounded, read-only metric queries on blinded RCAEval replays (no model calls)."""
from __future__ import annotations

import argparse
import csv
import gc
import gzip
import hashlib
import json
import math
import statistics
import tempfile
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from app import replay
from app.db import Database
from app.investigator import InvestigationEngine
from app.model_provider import SynthesisResult
from app.queue import Worker
from app.telemetry import ReadOnlyTelemetry, TelemetryObservation


ARMS = ("direct_rank", "fixed_one", "fixed_two", "conditional_two")
MIN_SCORE = 3.0
MIN_LEAD_RATIO = 1.25


def read_metrics(path):
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        names = next(reader)
        timestamp = names.index("time")
        columns = [(idx, name) for idx, name in enumerate(names) if "_" in name]
        rows = sorted(reader, key=lambda row: float(row[timestamp]))
    width = len(rows) // 4
    if width < 4 or not columns:
        raise ValueError("insufficient metric data")
    return columns, rows, width


def window_scores(data, window):
    """Per-service strongest median shift; use equal-sized reference and evaluation quarters."""
    columns, rows, width = data
    observed = rows[-2 * width:-width] if window == "early" else rows[-width:]
    scores = {}
    for idx, metric in columns:
        service = metric.split("_", 1)[0]
        base_values, obs_values = [], []
        for sample, values in ((rows[:width], base_values), (observed, obs_values)):
            for row in sample:
                raw = row[idx]
                if raw:
                    value = float(raw)
                    if math.isfinite(value):
                        values.append(value)
        if min(len(base_values), len(obs_values)) * 2 < width:
            continue
        base = statistics.median(base_values)
        current = statistics.median(obs_values)
        mad = statistics.median(abs(x - base) for x in base_values)
        scale = max(1.4826 * mad, 0.05 * abs(base), 1e-9)
        score = abs(current - base) / scale
        if service not in scores or score > scores[service]["score"]:
            scores[service] = {"metric": metric, "score": score, "reference": base, "observed": current}
    return scores


def rank(windows):
    # Only rank services measured in every requested window.
    common = set.intersection(*(set(scores) for scores in windows))
    ranked = [(service, statistics.mean(scores[service]["score"] for scores in windows)) for service in common]
    return sorted(ranked, key=lambda x: (-x[1], x[0]))


def supported(ranked):
    if not ranked:
        return False
    best = ranked[0][1]
    second = ranked[1][1] if len(ranked) > 1 else 0
    return best >= MIN_SCORE and best >= MIN_LEAD_RATIO * second


class WindowQueries:
    name = "rcaeval-local-metrics"

    def __init__(self, data, arm):
        self.data = data
        self.arm = arm
        self.results = {}

    def inspect(self, incident):
        self.results = {"early": window_scores(self.data, "early")}
        if self.arm == "fixed_two" or (self.arm == "conditional_two" and not supported(rank(self.results.values()))):
            self.results["late"] = window_scores(self.data, "late")
        return [
            TelemetryObservation(
                f"metrics:{window}", f"Metric shifts in {window} window",
                "Per-service strongest robust median shift against the first quarter.", 1.0,
                {"scores": scores},
            )
            for window, scores in self.results.items()
        ]


class MetricSynthesis:
    """Offline injected provider: only sees observation rows supplied by the investigator."""
    name = "offline-metric-rule"

    def synthesize(self, incident, observations, runbooks):
        ranked = rank([row.metadata["scores"] for row in observations])
        if not supported(ranked):
            return SynthesisResult(diagnosis="Insufficient evidence.", confidence=0.0, citations=[])
        return SynthesisResult(diagnosis=ranked[0][0], confidence=0.9, citations=[row.source for row in observations])


def replay_arm(case_id, data, arm, db):
    queries = WindowQueries(data, arm)
    start = time.perf_counter()
    accepted = []
    if arm == "direct_rank":
        observations = queries.inspect({})
        ranking = rank(queries.results.values())
        prediction = ranking[0][0] if ranking else None
        if prediction:
            accepted = [observations[0].source]
        status = "RANKED" if prediction else "NO_SERIES"
    else:
        db.insert_incident({
            "id": case_id, "service": "unknown", "severity": "SEV2", "status": "OPEN",
            "title": "Metric alert", "summary": "Investigate an abnormal metric window.", "source": "rcaeval",
        })
        engine = InvestigationEngine(
            db, telemetry=ReadOnlyTelemetry([queries]), provider=MetricSynthesis(),
            sleeper=lambda _: None, settings=SimpleNamespace(abstention_policy="abstain"), dispatch="queue",
        )
        run = engine.start(case_id)
        job = Worker(db, engine, name="pilot").run_once()
        if job is None or job.run_id != run["id"]:
            raise RuntimeError("worker did not claim this case")
        artifact = replay.build(db, run_id=run["id"])
        if not artifact["verification"]["ok"]:
            raise ValueError(f"invalid replay: {artifact['verification']['problems']}")
        status = artifact["run"]["status"]
        if status not in {"ABSTAINED", "AWAITING_APPROVAL"}:
            raise RuntimeError(f"unexpected run status {status}")
        event = next(e for e in artifact["timeline"] if e["kind"] == "diagnosis")
        accepted = event["metadata"]["citation_gate"]["accepted"]
        prediction = artifact["run"]["diagnosis"] if status == "AWAITING_APPROVAL" else None
        if prediction and not accepted:
            raise ValueError("uncited prediction")
    ranking = rank(queries.results.values())
    explanations = [{
        "service": service, "score": round(score, 4),
        "windows": {key: rows[service] for key, rows in queries.results.items()},
    } for service, score in ranking[:2]]
    return {
        "id": case_id, "arm": arm, "prediction": prediction, "status": status,
        "citations": accepted, "windows": list(queries.results), "ranking_top2": explanations,
        "queries": len(queries.results), "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
    }


def evaluate(dataset):
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf8"))
    case_ids = manifest["cases"]
    if len(set(case_ids)) != len(case_ids) or not case_ids:
        raise ValueError("case manifest must be nonempty and unique")
    predictions, hashes = [], {}
    with tempfile.TemporaryDirectory(prefix="signald-rcaeval-eval-") as tmp:
        databases = {arm: Database(Path(tmp) / f"{arm}.db") for arm in ARMS if arm != "direct_rank"}
        for case_id in case_ids:
            path = dataset / "observations" / f"{case_id}.csv.gz"
            hashes[case_id] = hashlib.sha256(path.read_bytes()).hexdigest()
            data = read_metrics(path)
            for arm in ARMS:
                try:
                    row = replay_arm(case_id, data, arm, databases.get(arm))
                except (ValueError, KeyError, RuntimeError, StopIteration) as exc:
                    row = {"id": case_id, "arm": arm, "status": "ERROR", "prediction": None, "error": str(exc)}
                predictions.append(row)
        del databases
        gc.collect()
    # Only the scoring pass can see case provenance or root-cause labels.
    gold = {r["id"]: r for r in json.loads((dataset / "gold.json").read_text(encoding="utf8"))}
    if set(gold) != set(case_ids) or any(hashes[k] != gold[k]["csv_gz_sha256"] for k in case_ids):
        raise ValueError("gold IDs or observation checksum mismatch")
    for row in predictions:
        label = gold[row["id"]]
        row.update(root_cause_service=label["root_cause_service"], dataset=label["dataset"], fault=label["fault"])
        row["correct"] = row["prediction"] == row["root_cause_service"]
    summary = {}
    for arm in ARMS:
        rows = [r for r in predictions if r["arm"] == arm]
        answered = sum(r["prediction"] is not None for r in rows)
        correct = sum(r["correct"] for r in rows)
        errors = sum(r["status"] == "ERROR" for r in rows)
        summary[arm] = {
            "cases": len(rows), "correct": correct, "answered": answered, "errors": errors,
            "top1_rate": correct / len(rows), "coverage": answered / len(rows),
            "wrong_given_answer": (answered - correct) / answered if answered else None,
            "queries_completed_runs": sum(r["queries"] for r in rows if "queries" in r),
            "status_counts": dict(Counter(r["status"] for r in rows)),
        }
    return {"protocol": "rcaeval-metric-windows-v1", "manifest": manifest, "summary": summary, "rows": predictions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = evaluate(args.data)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8")
    print(json.dumps(result["summary"], indent=2))
