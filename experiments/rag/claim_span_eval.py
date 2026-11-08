"""Deterministic claim-to-span gate evaluation.

The fixture uses 20 versioned runbook pairs (40 source records) and 100 claims:
supported, partial-support, unsupported, superseded, and unknown citations.
It intentionally does not call a model; this measures the control-plane gate
that must run after any model synthesis or verifier.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims  # noqa: E402


def build_fixture() -> tuple[list[GroundingSource], list[tuple[GroundingClaim, str]]]:
    sources: list[GroundingSource] = []
    cases: list[tuple[GroundingClaim, str]] = []
    for index in range(20):
        service = f"service-{index:02d}"
        current_id = f"rb-{index:02d}-current"
        stale_id = f"rb-{index:02d}-old"
        current_text = f"{service} current procedure inspect queue backlog and pause rollout before changing traffic"
        stale_text = f"{service} old procedure flush cache before changing traffic"
        sources.extend([
            GroundingSource(current_id, current_text, version="v4", status="active"),
            GroundingSource(stale_id, stale_text, version="v1", status="superseded"),
        ])
        cases.extend([
            (GroundingClaim(f"supported-{index}", f"{service} inspect queue backlog and pause rollout", (current_id,)), "supported"),
            (GroundingClaim(f"partial-{index}", f"{service} inspect queue backlog and rotate database credentials", (current_id,)), "partial"),
            (GroundingClaim(f"unsupported-{index}", f"{service} TLS certificate expired and database is unavailable", (current_id,)), "unsupported"),
            (GroundingClaim(f"stale-{index}", f"{service} old procedure flush cache", (stale_id,)), "unsupported"),
            (GroundingClaim(f"unknown-{index}", f"{service} inspect queue backlog", (f"missing-{index}",)), "unsupported"),
        ])
    return sources, cases


def run() -> dict[str, object]:
    sources, cases = build_fixture()
    rows: list[dict[str, object]] = []
    for claim, expected in cases:
        started = time.perf_counter()
        result = ground_claims([claim], sources)
        latency_ms = (time.perf_counter() - started) * 1000
        predicted = result["claims"][0]["status"]
        accepted = result["accepted_citations"]
        rows.append({
            "claim_id": claim.claim_id,
            "expected": expected,
            "predicted": predicted,
            "accepted_citations": accepted,
            "rejected_citations": result["rejected_citations"],
            "latency_ms": round(latency_ms, 6),
        })
    supported_rows = [row for row in rows if row["expected"] == "supported"]
    predicted_supported = [row for row in rows if row["predicted"] == "supported"]
    rejected_rows = [row for row in rows if row["expected"] == "unsupported"]
    stale_rows = [row for row in rows if str(row["claim_id"]).startswith("stale-")]
    unknown_rows = [row for row in rows if str(row["claim_id"]).startswith("unknown-")]
    metrics = {
        "cases": len(rows),
        "source_records": len(sources),
        "exact_status_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4),
        "supported_precision": round(sum(row["expected"] == "supported" for row in predicted_supported) / max(1, len(predicted_supported)), 4),
        "supported_recall": round(sum(row["predicted"] == "supported" for row in supported_rows) / len(supported_rows), 4),
        "unsupported_false_accept_rate": round(sum(bool(row["accepted_citations"]) for row in rejected_rows) / len(rejected_rows), 4),
        "stale_rejection_rate": round(sum(not row["accepted_citations"] for row in stale_rows) / len(stale_rows), 4),
        "unknown_rejection_rate": round(sum(not row["accepted_citations"] for row in unknown_rows) / len(unknown_rows), 4),
        "p50_latency_ms": round(statistics.median(float(row["latency_ms"]) for row in rows), 6),
        "p95_latency_ms": round(sorted(float(row["latency_ms"]) for row in rows)[int(len(rows) * 0.95) - 1], 6),
    }
    return {"fixture": "20 versioned runbook pairs / 100 claims", "metrics": metrics, "rows": rows}


if __name__ == "__main__":
    output = run()
    path = Path(__file__).with_name("claim_span_results.json")
    path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps({"fixture": output["fixture"], "metrics": output["metrics"]}, indent=2))
