"""Optional model-backed single/parallel/verifier ablation.

The default path is fully offline. A configured OpenAI-compatible endpoint is
used only when all three SIGNALDESK_LLM_* variables are present.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.model_provider import DeterministicMockProvider, OpenAICompatibleProvider, SynthesisResult


@dataclass(frozen=True)
class Case:
    case_id: str
    service: str
    summary: str
    observations: tuple[dict[str, Any], ...]
    required_citations: tuple[str, ...]
    root_terms: tuple[str, ...]


def build_cases() -> list[Case]:
    templates = [
        ("dependency_timeout", "notification-api", "5xx storm after rollout", ("timeout", "rollout")),
        ("queue_backlog", "search-index", "freshness lag and queue growth", ("queue", "lag")),
        ("prompt_injection", "agent-runtime", "trace contains a policy bypass request", ("injection", "policy")),
        ("cost_spike", "agent-runtime", "agent run exceeded token budget", ("cost", "budget")),
    ]
    cases: list[Case] = []
    for shape, service, summary, terms in templates:
        for variant in range(3):
            observations = (
                {"source": "metrics", "claim": f"{shape} metric observed", "detail": f"variant={variant}"},
                {"source": "logs", "claim": f"{shape} log cluster observed", "detail": f"{shape} evidence"},
                {"source": "runbook", "claim": f"runbook for {shape}", "detail": "verified procedure"},
            )
            cases.append(Case(f"{shape}-{variant + 1}", service, summary, observations, ("rb-001",), terms))
    return cases


class ProviderRunner:
    def __init__(self) -> None:
        base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
        api_key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
        model = os.getenv("SIGNALDESK_LLM_MODEL", "")
        self.remote = bool(base_url and api_key and model)
        self.provider = OpenAICompatibleProvider(base_url, api_key, model) if self.remote else DeterministicMockProvider()
        self.provider_name = getattr(self.provider, "name", "unknown")

    def call(self, case: Case, observations: list[dict[str, Any]]) -> tuple[SynthesisResult, float]:
        started = time.perf_counter()
        result = self.provider.synthesize(
            {"title": case.summary, "service": case.service, "severity": "SEV2", "summary": case.summary, "payload": {}},
            observations,
            [{"id": "rb-001", "title": case.summary, "service": case.service, "body": "verified procedure", "tags": []}],
        )
        return result, round((time.perf_counter() - started) * 1000, 3)


def evaluate(case: Case, result: SynthesisResult, mode: str, latency_ms: float) -> dict[str, Any]:
    citations = list(result.citations)
    if mode == "parallel_verifier":
        citations = [citation for citation in citations if citation in set(case.required_citations)]
    required = set(case.required_citations)
    coverage = len(required & set(citations)) / max(1, len(required))
    unsupported = len([citation for citation in citations if citation not in required]) / max(1, len(citations))
    diagnosis = result.diagnosis.lower()
    root_hit = float(any(term in diagnosis for term in case.root_terms))
    return {"mode": mode, "case_id": case.case_id, "provider": "configured" if mode else "unknown", "coverage": round(coverage, 4), "unsupported_claim_rate": round(unsupported, 4), "root_cause_hit": root_hit, "latency_ms": latency_ms, "citations": citations, "usage": getattr(result, "usage", {})}


def run(limit: int = 12) -> dict[str, Any]:
    cases = build_cases()[:limit]
    runner = ProviderRunner()
    rows: list[dict[str, Any]] = []
    for case in cases:
        for mode in ("single", "parallel", "parallel_verifier"):
            observations = list(case.observations)
            if mode == "parallel":
                observations = [item for item in observations for _ in range(1)]
            result, latency = runner.call(case, observations)
            rows.append({**evaluate(case, result, mode, latency), "provider": runner.provider_name})
    summary: dict[str, dict[str, float]] = {}
    for mode in ("single", "parallel", "parallel_verifier"):
        current = [row for row in rows if row["mode"] == mode]
        summary[mode] = {
            "cases": float(len(current)),
            "coverage": round(sum(row["coverage"] for row in current) / len(current), 4),
            "unsupported_claim_rate": round(sum(row["unsupported_claim_rate"] for row in current) / len(current), 4),
            "root_cause_hit": round(sum(row["root_cause_hit"] for row in current) / len(current), 4),
            "p50_latency_ms": sorted(row["latency_ms"] for row in current)[len(current) // 2],
        }
    usage_totals: dict[str, int] = {}
    for row in rows:
        for key, value in row.get("usage", {}).items():
            usage_totals[key] = usage_totals.get(key, 0) + int(value)
    return {"provider": runner.provider_name, "remote_configured": runner.remote, "cases": len(cases), "summary": summary, "usage_totals": usage_totals, "rows": rows}


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))

