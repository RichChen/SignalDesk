"""Open recorded RCAEval investigations in the local SignalDesk operator desk."""

from __future__ import annotations

import argparse
import gc
import gzip
import hashlib
import json
import os
import tempfile
from functools import partial
from pathlib import Path
from urllib.parse import urlencode

from scripts.demo_smoke import ROOT, _wait_for, configure_demo


CASES = {
    "01a6bb3ad12c8137": "Sock Shop",
    "00bc37632f473923": "Train Ticket",
}
V2_CASE_ID = "12af8c79f223d583"
V2_WORKLOAD_FIXTURE = ROOT / "scripts/fixtures/handoff_v2_workload.json"
DISCOVERY_CASES = {"507c8a23482285a8": "Online Boutique latency alert", "19f2adaa5f6bed93": "Online Boutique CPU alert"}
DISCOVERY_FIXTURES = ROOT / "scripts/fixtures/trace_discovery"


def read_linked_services(record):
    from experiments.rcaeval.candidate_discovery.rule import discover

    case_id = record["id"]
    raw = gzip.decompress((DISCOVERY_FIXTURES / f"{case_id}.spans.json.gz").read_bytes())
    if hashlib.sha256(raw).hexdigest() != record["trace_projection_sha256"]:
        raise ValueError("Recorded trace projection failed verification")
    # The shared rule reads the parent ID, service and start time from each span.
    spans = {(trace, span): (parent, service, None, start, None, None)
             for trace, span, parent, service, start in json.loads(raw)}
    ranked = record["metric_ranking"]
    discovery = discover([item["service"] for item in ranked], spans, record["windows"])
    return {"id": case_id, "metric_ranking": ranked, **discovery}


def load_windows(path: Path) -> dict:
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    windows = {}
    for row in rows:
        case_id = row["id"]
        if case_id in CASES and row["arm"] == "fixed_one":
            if case_id in windows:
                raise ValueError(f"Duplicate early window for {case_id}")
            windows[case_id] = {
                candidate["service"]: candidate["windows"]["early"]
                for candidate in row["ranking_top2"]
            }
    if windows.keys() != CASES.keys() or any(len(scores) != 2 for scores in windows.values()):
        raise ValueError("Both recorded cases require two candidate measurements")
    return windows


def load_v2_windows(path: Path) -> dict:
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    candidates = [row["with_scale_check"]["top2"] for row in rows if row["id"] == V2_CASE_ID]
    if len(candidates) != 1:
        raise ValueError("Expected one early window for the V2 case")
    scores = {
        item["service"]: {key: item[key] for key in ("metric", "reference", "observed", "score")}
        for item in candidates[0]
    }
    if len(scores) != 2:
        raise ValueError("The V2 case requires two recorded candidate measurements")
    return {V2_CASE_ID: scores}


def read_recorded_workload(case_id: str, window: str, services: tuple[str, ...]) -> dict:
    record = json.loads(V2_WORKLOAD_FIXTURE.read_text(encoding="utf-8"))
    if record["id"] != case_id or record["window"] != window or set(record["workload"]) != set(services):
        raise LookupError("No recorded workload for this case, window, and candidate pair")
    return record


class RecordedWindow:
    name = "rcaeval-recorded-metrics"

    def __init__(self, windows, dataset="RE1"):
        self.windows = windows
        self.dataset = dataset

    def inspect(self, incident):
        from app.telemetry import TelemetryObservation

        scores = self.windows.get(incident["id"])
        if not scores:
            return []
        readings = [
            f"{service}: {sample['metric']} median {sample['reference']:.4g} to "
            f"{sample['observed']:.4g} (normalized shift {sample['score']:.2f})"
            for service, sample in scores.items()
        ]
        return [TelemetryObservation(
            "metrics:early", f"RCAEval {self.dataset} | early metric window", ". ".join(readings), 1.0,
            {"case_id": incident["id"], "window": "early", "scores": scores},
        )]


class RecordedOutcomeContext(RecordedWindow):
    def inspect(self, incident):
        from app.outcome_context import needs_outcome_check
        from app.telemetry import TelemetryObservation
        from experiments.rcaeval.evaluate import rank, supported

        observations = super().inspect(incident)
        if not observations:
            return observations
        early = observations[0]
        early.metadata["direction_review"] = True
        scores = early.metadata["scores"]
        ranked = rank([scores])
        if not supported(ranked):
            return observations
        service = ranked[0][0]
        sample = scores[service]
        if not needs_outcome_check(service, sample["metric"], sample["reference"], sample["observed"]):
            return observations

        window = early.metadata["window"]
        services = tuple(service for service, _ in ranked)
        metadata = {"window": window, "basis_source": early.source, "check": "outcome_context"}

        try:
            record = read_recorded_workload(incident["id"], window, services)
        except (OSError, LookupError):
            metadata.update(readings=[], missing=["recorded workload", "per-candidate failure rates", "matched request traces"])
            detail = "The recorded workload for these candidates and this window was unavailable."
        else:
            readings = [{"service": service, **record["workload"][service]} for service in services]
            metadata.update(
                readings=readings,
                missing=record["unavailable_in_this_query"],
                provenance={key: record[key] for key in (
                    "source", "source_sha256", "aggregation", "reference_unix_seconds", "observed_unix_seconds",
                )},
            )
            summaries = [
                f"{reading['service']} workload median {reading['reference']:.3f} to {reading['observed']:.3f}"
                for reading in readings
            ]
            detail = ". ".join(summaries) + ". The metrics query did not capture per-candidate failure rates or matched request traces."

        return [early, TelemetryObservation(
            "metrics:followup", "RCAEval RE2-TT | same-window request context", detail, 1.0, metadata,
        )]


class RecordedMetricRule:
    name = "offline-metric-rule"

    def synthesize(self, incident, observations, runbooks):
        from app.model_provider import SynthesisResult
        from experiments.rcaeval.evaluate import MIN_LEAD_RATIO, rank, supported

        score_rows = [row for row in observations if row.metadata.get("scores")]
        windows = [row.metadata["scores"] for row in score_rows]
        ranked = rank(windows) if windows else []
        if supported(ranked):
            service = ranked[0][0]
            citations = [row.source for row in score_rows]
            diagnosis = f"Leading candidate: {service} in the early metric window."
            early = next((row for row in score_rows if row.metadata.get("direction_review") is True), None)
            if early is not None:
                from app.outcome_context import review_decision

                followup = next((row for row in observations if (
                    row.source == "metrics:followup"
                    and row.metadata.get("basis_source") == early.source
                    and row.metadata.get("window") == early.metadata.get("window")
                    and row.metadata.get("check") == "outcome_context"
                )), None)
                sample = early.metadata["scores"][service]
                readings = followup.metadata.get("readings", []) if followup is not None else []
                decision = review_decision(service, sample["metric"], sample["reference"], sample["observed"], readings)
                if decision != "not_applicable" and followup is not None:
                    citations.append(followup.source)
                if decision == "abstain":
                    reason = (
                        "The leading latency percentile fell. The metrics available in this replay leave request outcomes "
                        "and the initiating service unresolved."
                    )
                    return SynthesisResult(diagnosis=reason, confidence=0.0, citations=citations, abstention_detail=reason)
                if decision == "retain":
                    diagnosis += " The candidate's same-window error signal rose."
            return SynthesisResult(
                diagnosis=diagnosis, confidence=0.9, citations=citations,
            )
        reason = "Insufficient metric evidence."
        if len(ranked) >= 2 and ranked[1][1] > 0 and ranked[0][1] < MIN_LEAD_RATIO * ranked[1][1]:
            (first, best), (second, runner_up) = ranked[:2]
            reason = (
                f"Insufficient evidence to distinguish {first} from {second}. "
                f"The leading normalized shift is {best / runner_up:.2f}x the runner-up. "
                f"This rule requires at least {MIN_LEAD_RATIO}x."
            )
        return SynthesisResult(diagnosis=reason, confidence=0.0, citations=[], abstention_detail=reason)


class ShortlistReview:
    """The discovery replay asks an operator to investigate candidates."""

    name = "offline-shortlist-review"

    def synthesize(self, incident, observations, runbooks):
        from app.model_provider import SynthesisResult

        reason = "The metrics supply a service shortlist. The initiating service still needs corroboration."
        return SynthesisResult(diagnosis=reason, confidence=0.0, citations=[item.source for item in observations],
                               abstention_detail=reason)


def serve(port: int, db_path: Path, *, v2: bool = False, discovery: bool = False) -> None:
    configure_demo("off", db_path, seed_demo=False)
    os.environ.update(
        SIGNALDESK_ABSTENTION_POLICY="abstain",
        SIGNALDESK_ABSTENTION_CONFIDENCE_FLOOR="0.45",
        SIGNALDESK_MEMORY_IN_DIAGNOSIS="0",
    )

    import uvicorn
    from app.config import settings

    if settings.db_path != str(db_path):
        raise RuntimeError("Run the handoff demo in a fresh Python process to use its isolated database")

    from app import main as service
    from app.telemetry import ReadOnlyTelemetry

    if discovery:
        cases = DISCOVERY_CASES
        records = {key: json.loads((DISCOVERY_FIXTURES / f"{key}.metrics.json").read_bytes()) for key in cases}
        if any(record["id"] != key for key, record in records.items()):
            raise ValueError("Recording and alert identifiers differ")
        windows = {key: {item["service"]: item for item in record["metric_ranking"][:2]}
                   for key, record in records.items()}
        connector = RecordedWindow(windows, dataset="Online Boutique")
    elif v2:
        cases = {V2_CASE_ID: "Train Ticket V2"}
        windows = load_v2_windows(ROOT / "experiments/rcaeval/zero_baseline/RESULTS.json")
        connector = RecordedOutcomeContext(windows, dataset="RE2-TT")
    else:
        cases = CASES
        windows = load_windows(ROOT / "experiments/rcaeval/PILOT_RESULTS.json")
        connector = RecordedWindow(windows)
    service.engine.telemetry = ReadOnlyTelemetry([connector])
    service.engine.provider = ShortlistReview() if discovery else RecordedMetricRule()
    for case_id, system in cases.items():
        service.db.insert_incident({
            "id": case_id, "service": "unknown", "severity": "SEV2", "status": "OPEN",
            "title": f"{system} | metric alert",
            "summary": "Review the two strongest service-level shifts in the recorded early window.",
            "source": "rcaeval",
        })
        run_id = service.engine.start(case_id)["id"]
        if discovery:
            service.trace_discovery_registry.register(run_id, case_id, partial(read_linked_services, records[case_id]))
        result = _wait_for(
            lambda: (run if (run := service.db.get_run(run_id))
                     and run["status"] in {"ABSTAINED", "AWAITING_APPROVAL", "FAILED"} else None),
            timeout_seconds=30,
        )
        if result["status"] == "FAILED":
            raise RuntimeError(f"Investigation failed for {case_id}: {result.get('error')}")
        query = urlencode({"incident": case_id, "run": run_id})
        print(f"{system} ({result['status']}): http://127.0.0.1:{port}/?{query}#handoff", flush=True)
    uvicorn.run(service.app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--v2", action="store_true", help="run the recorded one-query Train Ticket investigation")
    mode.add_argument("--discovery", action="store_true", help="check linked services on demand for two recorded alerts")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with tempfile.TemporaryDirectory(prefix="signaldesk-handoff-") as folder:
        try:
            serve(args.port, Path(folder) / "desk.sqlite", v2=args.v2, discovery=args.discovery)
        finally:
            # sqlite3 connections can retain a statement cache until cyclic collection on Windows.
            gc.collect()
