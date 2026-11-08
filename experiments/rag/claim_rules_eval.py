"""Rule-enhanced claim grounding spike.

This remains an offline evaluator. It adds small, explicit rules for polarity,
numeric/time compatibility, synonym normalization, and cross-source evidence
composition on the same fixture used by ``claim_generalization_eval.py``.
It is intentionally not wired into the live diagnosis path: the rules are
English-specific and still require human-checked coverage before promotion.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import ACTIVE_STATUSES, REJECTED_STATUSES, GroundingClaim, GroundingSource
from experiments.rag.claim_generalization_eval import build_fixture


STOP = {
    "a", "an", "and", "are", "as", "at", "be", "before", "by", "for", "from",
    "had", "in", "is", "it", "of", "on", "or", "that", "the", "to", "was", "were", "with",
}
SYNONYMS = {
    "check": "inspect", "checks": "inspect", "checking": "inspect",
    "stop": "pause", "stops": "pause", "stopped": "pause",
    "started": "start", "increased": "increase", "rose": "rise",
    "deployed": "deploy", "degraded": "degrade",
}
NEGATION = {"no", "not", "never", "without", "neither", "nor", "didn't", "didnt"}


def tokens(text: str) -> list[str]:
    values = []
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*", text.lower()):
        if raw in STOP or len(raw) <= 2 or re.fullmatch(r"service-\d+", raw):
            continue
        raw = SYNONYMS.get(raw, raw)
        if raw.endswith("ies") and len(raw) > 4:
            raw = raw[:-3] + "y"
        elif raw.endswith("s") and not raw.endswith("ss") and len(raw) > 3:
            raw = raw[:-1]
        values.append(raw)
    return values


def has_negation(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in NEGATION)


def numeric_markers(text: str) -> set[str]:
    lowered = re.sub(r"\bservice-\d+\b", "", text.lower()).replace("percent", "%")
    values = set(re.findall(r"\b\d+(?:\.\d+)?\s*%?\b", lowered))
    values.update(re.findall(r"\b\d{1,2}:\d{2}\b", lowered))
    return {value.replace(" ", "") for value in values}


def compatible(claim: str, evidence: str) -> bool:
    if has_negation(claim) != has_negation(evidence):
        return False
    claim_numbers = numeric_markers(claim)
    evidence_numbers = numeric_markers(evidence)
    if claim_numbers and evidence_numbers and not claim_numbers.issubset(evidence_numbers):
        return False
    return True


def evaluate_claim(claim: GroundingClaim, cited: list[GroundingSource]) -> dict[str, Any]:
    if not cited:
        return {"status": "unsupported", "accepted": [], "rejected": []}
    accepted: list[str] = []
    rejected: list[dict[str, str]] = []
    evidence_text = []
    for source in cited:
        if source.status in REJECTED_STATUSES:
            rejected.append({"source_id": source.source_id, "reason": f"status_{source.status}"})
            continue
        if source.status not in ACTIVE_STATUSES:
            rejected.append({"source_id": source.source_id, "reason": f"status_not_active:{source.status}"})
            continue
        evidence_text.append(source.text)
    combined = " ".join(evidence_text)
    if not evidence_text or not compatible(claim.text, combined):
        return {"status": "unsupported", "accepted": [], "rejected": rejected}
    claim_terms = set(tokens(claim.text))
    evidence_terms = set(tokens(combined))
    score = len(claim_terms & evidence_terms) / max(1, len(claim_terms))
    if score >= 0.8:
        status = "supported"
        accepted = [source.source_id for source in cited if source.status in ACTIVE_STATUSES]
    elif score >= 0.35:
        status = "partial"
    else:
        status = "unsupported"
    return {"status": status, "accepted": accepted, "rejected": rejected, "score": round(score, 4)}


def evaluate() -> dict[str, Any]:
    sources, cases = build_fixture()
    catalog = {source.source_id: source for source in sources}
    rows = []
    for case in cases:
        started = time.perf_counter()
        cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]
        result = evaluate_claim(case.claim, cited)
        rows.append({
            "claim_id": case.claim.claim_id,
            "category": case.category,
            "expected": case.expected,
            "predicted": result["status"],
            "accepted": result.get("accepted", []),
            "rejected": result.get("rejected", []),
            "latency_ms": round((time.perf_counter() - started) * 1000, 6),
        })
    categories = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        categories[category] = {
            "cases": len(subset),
            "status_accuracy": round(sum(row["expected"] == row["predicted"] for row in subset) / len(subset), 4),
            "supported_rate": round(sum(row["predicted"] == "supported" for row in subset) / len(subset), 4),
            "false_accept_rate": round(sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in subset) / len(subset), 4),
        }
    supported_gold = [row for row in rows if row["expected"] == "supported"]
    predicted_supported = [row for row in rows if row["predicted"] == "supported"]
    latencies = sorted(row["latency_ms"] for row in rows)
    metrics = {
        "cases": len(rows),
        "exact_status_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4),
        "supported_precision": round(sum(row["expected"] == "supported" for row in predicted_supported) / max(1, len(predicted_supported)), 4),
        "supported_recall": round(sum(row["predicted"] == "supported" for row in supported_gold) / max(1, len(supported_gold)), 4),
        "negation_false_accept_rate": categories["negation"]["false_accept_rate"],
        "numeric_conflict_false_accept_rate": categories["numeric_conflict"]["false_accept_rate"],
        "temporal_conflict_false_accept_rate": categories["temporal_conflict"]["false_accept_rate"],
        "cross_source_recall": categories["cross_source"]["supported_rate"],
        "paraphrase_recall": categories["paraphrase"]["supported_rate"],
        "stale_rejection_rate": 1.0 - categories["stale"]["false_accept_rate"],
        "unknown_rejection_rate": 1.0 - categories["unknown"]["false_accept_rate"],
        "p50_latency_ms": round(statistics.median(latencies), 6),
        "p95_latency_ms": round(latencies[int(len(latencies) * 0.95) - 1], 6),
    }
    return {"fixture": "same 20 services / 200 claims", "rules": ["synonym normalization", "polarity compatibility", "numeric/time compatibility", "cross-source composition"], "metrics": metrics, "by_category": categories, "rows": rows}


if __name__ == "__main__":
    result = evaluate()
    Path(__file__).with_name("claim_rules_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("fixture", "rules", "metrics", "by_category")}, indent=2))
