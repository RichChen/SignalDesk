"""Generalization gate for deterministic claim-to-span grounding.

This fixture adds controlled negation, numeric and temporal conflicts, claims
that require two sources, paraphrases, partial support, stale versions and
unknown citations. Labels are generated from the fixture contract; the
``review_like`` subset is a deterministic audit sample and is not human
annotation. No model or network call is used.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims  # noqa: E402


@dataclass(frozen=True)
class Case:
    claim: GroundingClaim
    expected: str
    category: str
    review_like: bool


def build_fixture() -> tuple[list[GroundingSource], list[Case]]:
    sources: list[GroundingSource] = []
    cases: list[Case] = []
    for index in range(20):
        service = f"service-{index:02d}"
        metrics = f"metrics-{index:02d}"
        logs = f"logs-{index:02d}"
        deploy = f"deploy-{index:02d}"
        current = f"rb-{index:02d}-current"
        stale = f"rb-{index:02d}-old"
        sources.extend([
            GroundingSource(metrics, "error rate rose to 14 percent between 10:00 and 10:10", "observation"),
            GroundingSource(logs, "redis connection timeout retries increased on checkout requests", "observation"),
            GroundingSource(deploy, "release r42 deployed at 09:53 before the alert", "observation"),
            GroundingSource(current, f"{service} procedure inspect Redis timeout retries and pause release r42 before changing traffic", version="v4", status="active"),
            GroundingSource(stale, f"{service} old procedure flush DNS cache before changing traffic", version="v1", status="superseded"),
        ])
        rows = [
            ("exact", f"{service} inspect Redis timeout retries and pause release r42", (current,), "supported"),
            ("paraphrase", f"{service} check Redis timeout retries then stop release r42", (current,), "supported"),
            ("negation", "no redis connection timeout retries increased", (logs,), "unsupported"),
            ("numeric_conflict", "error rate rose to 2 percent between 10:00 and 10:10", (metrics,), "unsupported"),
            ("temporal_conflict", "release r42 deployed at 10:30 before the alert", (deploy,), "unsupported"),
            ("cross_source", f"{service} had 14 percent errors and release r42 deployed before the alert", (metrics, deploy), "supported"),
            ("partial", f"{service} inspect Redis timeout retries and rotate database credentials", (current,), "partial"),
            ("unsupported", f"{service} database storage is full and TLS certificates expired", (current,), "unsupported"),
            ("stale", f"{service} old procedure flush DNS cache", (stale,), "unsupported"),
            ("unknown", f"{service} inspect Redis timeout retries", (f"missing-{index:02d}",), "unsupported"),
        ]
        for category, text, citations, expected in rows:
            cases.append(Case(
                GroundingClaim(f"{category}-{index:02d}", text, citations),
                expected,
                category,
                review_like=index < 2,
            ))
    return sources, cases


def evaluate() -> dict[str, Any]:
    sources, cases = build_fixture()
    rows: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        report = ground_claims([case.claim], sources)
        elapsed = (time.perf_counter() - started) * 1000
        predicted = str(report["claims"][0]["status"])
        rows.append({
            "claim_id": case.claim.claim_id,
            "category": case.category,
            "expected": case.expected,
            "predicted": predicted,
            "accepted_citations": report["accepted_citations"],
            "rejected_citations": report["rejected_citations"],
            "latency_ms": round(elapsed, 6),
            "review_like": case.review_like,
        })

    supported_gold = [row for row in rows if row["expected"] == "supported"]
    predicted_supported = [row for row in rows if row["predicted"] == "supported"]
    unsupported_gold = [row for row in rows if row["expected"] == "unsupported"]
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({row["category"] for row in rows}):
        current = [row for row in rows if row["category"] == category]
        by_category[category] = {
            "cases": len(current),
            "expected_supported_rate": round(sum(row["expected"] == "supported" for row in current) / len(current), 4),
            "predicted_supported_rate": round(sum(row["predicted"] == "supported" for row in current) / len(current), 4),
            "false_accept_rate": round(sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in current) / len(current), 4),
            "exact_status_accuracy": round(sum(row["expected"] == row["predicted"] for row in current) / len(current), 4),
        }

    review_rows = [row for row in rows if row["review_like"]]
    latencies = sorted(float(row["latency_ms"]) for row in rows)
    review_latencies = sorted(float(row["latency_ms"]) for row in review_rows)
    metrics = {
        "cases": len(rows),
        "source_records": len(sources),
        "category_counts": dict(Counter(row["category"] for row in rows)),
        "exact_status_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4),
        "supported_precision": round(sum(row["expected"] == "supported" for row in predicted_supported) / max(1, len(predicted_supported)), 4),
        "supported_recall": round(sum(row["predicted"] == "supported" for row in supported_gold) / len(supported_gold), 4),
        "unsupported_false_accept_rate": round(sum(row["predicted"] == "supported" for row in unsupported_gold) / len(unsupported_gold), 4),
        "negation_false_accept_rate": by_category["negation"]["false_accept_rate"],
        "numeric_conflict_false_accept_rate": by_category["numeric_conflict"]["false_accept_rate"],
        "temporal_conflict_false_accept_rate": by_category["temporal_conflict"]["false_accept_rate"],
        "cross_source_recall": by_category["cross_source"]["predicted_supported_rate"],
        "stale_rejection_rate": 1.0 - by_category["stale"]["false_accept_rate"],
        "unknown_rejection_rate": 1.0 - by_category["unknown"]["false_accept_rate"],
        "review_like_cases": len(review_rows),
        "review_like_accuracy": round(sum(row["expected"] == row["predicted"] for row in review_rows) / len(review_rows), 4),
        "p50_latency_ms": round(statistics.median(latencies), 6),
        "p95_latency_ms": round(latencies[int(len(latencies) * 0.95) - 1], 6),
        "review_like_p95_latency_ms": round(review_latencies[int(len(review_latencies) * 0.95) - 1], 6),
    }
    return {
        "fixture": "20 services / 200 claims / 100 source records",
        "labeling": "rule-generated labels; review_like is a deterministic audit subset, not human annotation",
        "metrics": metrics,
        "by_category": by_category,
        "rows": rows,
    }


if __name__ == "__main__":
    output = evaluate()
    Path(__file__).with_name("claim_generalization_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps({key: output[key] for key in ("fixture", "labeling", "metrics", "by_category")}, indent=2))
