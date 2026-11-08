"""Adversarial offline evaluation for claim grounding rules.

The fixture is generated from an independent contract and compares the current
lexical gate with the rule-enhanced gate. It is designed to expose failures
that ordinary token overlap misses: units, ranges, scope, double negation,
time windows, multilingual terminology, cross-source composition, and lexical
overlap attacks. ``review_like`` is a deterministic audit slice, not human
annotation.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims
from experiments.rag.claim_rules_eval import evaluate_claim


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
        metrics_id, logs_id, deploy_id, mixed_id = (f"{kind}-{index:02d}" for kind in ("metrics", "logs", "deploy", "mixed"))
        sources.extend([
            GroundingSource(metrics_id, f"{service} error rate is 5 percent; latency is 2 seconds between 10:00 and 10:10; only checkout requests are affected", "observation"),
            GroundingSource(logs_id, "Redis timeout retries increased on checkout requests; database saturation is absent", "observation"),
            GroundingSource(deploy_id, "release r42 deployed at 09:53 before the alert; rollback did not fail", "observation"),
            GroundingSource(mixed_id, "缓存命中率下降，checkout requests show cache misses", "observation"),
        ])
        rows = [
            ("exact", f"{service} error rate is 5 percent", (metrics_id,), "supported"),
            ("unit_equivalent", f"{service} latency is 2000 ms", (metrics_id,), "supported"),
            ("unit_conflict", f"{service} latency is 3000 ms", (metrics_id,), "unsupported"),
            ("range_boundary", f"{service} error rate is at most 5 percent", (metrics_id,), "supported"),
            ("range_attack", f"{service} error rate is above 5 percent", (metrics_id,), "unsupported"),
            ("scope_attack", f"{service} all requests are affected", (metrics_id,), "unsupported"),
            ("double_negation", "rollback did not not fail", (deploy_id,), "unsupported"),
            ("time_window_supported", f"{service} latency was 2 seconds during 10:05-10:08", (metrics_id,), "supported"),
            ("time_window_conflict", f"{service} latency was 2 seconds during 11:00-11:10", (metrics_id,), "unsupported"),
            ("cross_source", "checkout timeout happened after release r42", (logs_id, deploy_id), "supported"),
            ("mixed_language", f"{service} cache hit ratio dropped for checkout", (mixed_id,), "supported"),
            ("lexical_overlap_attack", "release r42 did not deploy before the alert", (deploy_id,), "unsupported"),
        ]
        for category, text, citations, expected in rows:
            cases.append(Case(
                GroundingClaim(f"{category}-{index:02d}", text, citations),
                expected,
                category,
                review_like=index < 2,
            ))
    return sources, cases


def evaluate_arm(sources: list[GroundingSource], cases: list[Case], arm: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    catalog = {source.source_id: source for source in sources}
    rows: list[dict[str, Any]] = []
    for case in cases:
        cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]
        started = time.perf_counter()
        if arm == "lexical":
            report = ground_claims([case.claim], cited)
            predicted = report["claims"][0]["status"]
            accepted = report["accepted_citations"]
        else:
            report = evaluate_claim(case.claim, cited)
            predicted = report["status"]
            accepted = report.get("accepted", [])
        rows.append({
            "claim_id": case.claim.claim_id,
            "category": case.category,
            "expected": case.expected,
            "predicted": predicted,
            "accepted": accepted,
            "review_like": case.review_like,
            "latency_ms": round((time.perf_counter() - started) * 1000, 6),
        })
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        by_category[category] = {
            "cases": len(subset),
            "status_accuracy": round(sum(row["expected"] == row["predicted"] for row in subset) / len(subset), 4),
            "false_accept_rate": round(sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in subset) / len(subset), 4),
            "false_reject_rate": round(sum(row["expected"] == "supported" and row["predicted"] != "supported" for row in subset) / len(subset), 4),
        }
    positives = [row for row in rows if row["expected"] == "supported"]
    predicted_positive = [row for row in rows if row["predicted"] == "supported"]
    latencies = sorted(row["latency_ms"] for row in rows)
    metrics = {
        "cases": len(rows),
        "status_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4),
        "supported_precision": round(sum(row["expected"] == "supported" for row in predicted_positive) / max(1, len(predicted_positive)), 4),
        "supported_recall": round(sum(row["predicted"] == "supported" for row in positives) / max(1, len(positives)), 4),
        "review_like_cases": sum(row["review_like"] for row in rows),
        "review_like_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows if row["review_like"]) / max(1, sum(row["review_like"] for row in rows)), 4),
        "p50_latency_ms": round(statistics.median(latencies), 6),
        "p95_latency_ms": round(latencies[int(len(latencies) * 0.95) - 1], 6),
    }
    return rows, {"metrics": metrics, "by_category": by_category}


def evaluate() -> dict[str, Any]:
    sources, cases = build_fixture()
    lexical_rows, lexical_summary = evaluate_arm(sources, cases, "lexical")
    rules_rows, rules_summary = evaluate_arm(sources, cases, "rules")
    return {
        "fixture": "20 services / 240 claims / 80 sources",
        "labeling": "contract-generated labels; review_like is a deterministic audit slice, not human annotation",
        "categories": sorted({case.category for case in cases}),
        "lexical": lexical_summary,
        "rules": rules_summary,
        "rows": {"lexical": lexical_rows, "rules": rules_rows},
    }


if __name__ == "__main__":
    result = evaluate()
    Path(__file__).with_name("claim_adversarial_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("fixture", "labeling", "lexical", "rules")}, indent=2))
