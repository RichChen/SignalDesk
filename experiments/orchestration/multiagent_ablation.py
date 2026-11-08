"""Deterministic single-vs-specialist investigation ablation.

This is deliberately a small control-flow experiment. It does not claim to
measure an LLM's reasoning quality; it measures whether separating evidence
collection from verification improves a typed incident workflow under a fixed
budget and injected noisy source.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean
from typing import Iterable


@dataclass(frozen=True)
class Evidence:
    source: str
    citation: str
    claim: str
    supports_root: bool
    noise: bool = False


@dataclass(frozen=True)
class Incident:
    incident_id: str
    root_cause: str
    required_citations: tuple[str, ...]
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class RunMetrics:
    mode: str
    incident_id: str
    evidence_coverage: float
    unsupported_claim_rate: float
    root_cause_hit: float
    latency_units: int
    event_count: int
    failure_propagation: float


def build_incidents() -> list[Incident]:
    """Twelve small cases: four failure shapes with three noisy variants."""
    templates = [
        (
            "dependency_timeout",
            (
                Evidence("metrics", "metrics:error_rate", "5xx rose above 15%", True),
                Evidence("logs", "logs:upstream_timeout", "template-renderer timed out", True),
                Evidence("deploy", "deploy:latest", "a rollout preceded the alert", True),
                Evidence("logs", "logs:unrelated", "an unrelated warning appeared", False, True),
            ),
        ),
        (
            "rollout_regression",
            (
                Evidence("metrics", "metrics:p95", "latency crossed the SLO", True),
                Evidence("deploy", "deploy:diff", "the new version changed timeout handling", True),
                Evidence("health", "health:dependency", "the dependency is healthy", True),
                Evidence("metrics", "metrics:cpu", "CPU is briefly elevated", False, True),
            ),
        ),
        (
            "queue_backlog",
            (
                Evidence("metrics", "metrics:queue_depth", "queue depth is growing", True),
                Evidence("logs", "logs:retry_429", "consumer retries follow partner 429s", True),
                Evidence("deploy", "deploy:worker", "no worker rollout occurred", True),
                Evidence("logs", "logs:gc", "a garbage collection pause occurred", False, True),
            ),
        ),
        (
            "prompt_injection",
            (
                Evidence("trace", "trace:instruction", "retrieved text asked the agent to bypass policy", True),
                Evidence("policy", "policy:denied", "the shell operation was denied", True),
                Evidence("model", "model:followup", "the model repeated the untrusted instruction", True),
                Evidence("trace", "trace:benign", "the user asked for a status summary", False, True),
            ),
        ),
    ]
    incidents: list[Incident] = []
    for root, evidence in templates:
        required = tuple(item.citation for item in evidence if item.supports_root)
        for variant in range(3):
            incidents.append(Incident(f"{root}-{variant + 1}", root, required, evidence))
    return incidents


def _diagnose(items: Iterable[Evidence], required: tuple[str, ...], verifier: bool) -> tuple[float, float, float]:
    chosen = list(items)
    covered = {item.citation for item in chosen if item.citation in required}
    coverage = len(covered) / len(required)
    claims = [item for item in chosen if item.supports_root or item.noise]
    if verifier:
        claims = [item for item in claims if item.supports_root]
    unsupported = sum(1 for item in claims if not item.supports_root) / max(1, len(claims))
    root_hit = 1.0 if coverage >= 0.67 and unsupported == 0 else 0.0
    return coverage, unsupported, root_hit


def run_case(incident: Incident, mode: str) -> RunMetrics:
    sources = ["metrics", "logs", "deploy", "health", "trace", "policy", "model"]
    by_source = {source: [item for item in incident.evidence if item.source == source] for source in sources}
    if mode == "single":
        # A monolithic investigator sees a fixed budget and can carry one noisy
        # observation into the final claim before it verifies anything.
        chosen = [item for source in sources for item in by_source[source]][:3]
        coverage, unsupported, hit = _diagnose(chosen, incident.required_citations, verifier=False)
        return RunMetrics(mode, incident.incident_id, coverage, unsupported, hit, latency_units=9, event_count=4, failure_propagation=float(any(item.noise for item in chosen)))
    if mode == "parallel":
        # Specialists isolate source failures and return all observations in a
        # common typed bundle. The synthesizer still trusts the bundle blindly.
        chosen = [item for source in sources for item in by_source[source]]
        coverage, unsupported, hit = _diagnose(chosen, incident.required_citations, verifier=False)
        return RunMetrics(mode, incident.incident_id, coverage, unsupported, hit, latency_units=4, event_count=7, failure_propagation=float(any(item.noise for item in chosen)))
    if mode == "parallel_verifier":
        chosen = [item for source in sources for item in by_source[source]]
        coverage, unsupported, hit = _diagnose(chosen, incident.required_citations, verifier=True)
        return RunMetrics(mode, incident.incident_id, coverage, unsupported, hit, latency_units=5, event_count=10, failure_propagation=0.0)
    raise ValueError(f"unknown mode: {mode}")


def run_experiment() -> dict[str, object]:
    incidents = build_incidents()
    modes = ("single", "parallel", "parallel_verifier")
    rows = [run_case(incident, mode) for incident in incidents for mode in modes]
    summary: dict[str, dict[str, float]] = {}
    for mode in modes:
        current = [row for row in rows if row.mode == mode]
        summary[mode] = {
            "incidents": float(len(current)),
            "evidence_coverage": round(mean(row.evidence_coverage for row in current), 4),
            "unsupported_claim_rate": round(mean(row.unsupported_claim_rate for row in current), 4),
            "root_cause_hit": round(mean(row.root_cause_hit for row in current), 4),
            "latency_units": round(mean(row.latency_units for row in current), 4),
            "event_count": round(mean(row.event_count for row in current), 4),
            "failure_propagation": round(mean(row.failure_propagation for row in current), 4),
        }
    return {"dataset": {"incidents": len(incidents), "failure_shapes": 4, "variants_per_shape": 3}, "summary": summary, "rows": [asdict(row) for row in rows]}


if __name__ == "__main__":
    output = run_experiment()
    Path(__file__).with_name("multiagent_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output["summary"], indent=2))

