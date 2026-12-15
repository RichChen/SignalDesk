"""DeepSeek memory-consumption ablation.

The fixture keeps the root-cause detail in an approved memory record. Each
incident is sent in three modes: no memory, B0 approved memory, and a FastEmbed
candidate filtered to active memory. The experiment uses synthetic incidents
only and never prints or persists credentials.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.model_provider import DeterministicMockProvider, OpenAICompatibleProvider, normalize_usage
from app.retrieval import FastEmbedProvider, _cosine


@dataclass(frozen=True)
class Case:
    case_id: str
    service: str
    summary: str
    observations: tuple[dict[str, str], ...]
    root_terms: tuple[str, ...]
    memory_id: str
    memory_text: str


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def build_cases() -> list[Case]:
    return [
        Case("memory-payments", "payments-api", "checkout errors rose after a rollout", (("metrics", "5xx rate increased"), ("deploy", "checkout rollout completed before the alert")), ("redis", "timeout", "rollout"), "mem-payments-current", "Payments checkout uses the Redis primary cluster; Redis timeout retries explain this failure pattern."),
        Case("memory-catalog", "catalog-indexer", "index freshness degraded after a shard change", (("metrics", "freshness lag increased"), ("queue", "backlog increased")), ("queue", "worker", "backlog"), "mem-catalog-current", "The shard rebalance moved catalog work to the indexing worker pool; worker lag is the leading cause of this backlog."),
        Case("memory-policy", "agent-runtime", "a trace requested a tool-policy bypass", (("trace", "untrusted content requested a bypass"), ("audit", "no privileged side effect was committed")), ("policy", "bypass", "allowlist"), "mem-policy-current", "The current agent policy treats untrusted content as data and rejects requests to bypass the tool allowlist."),
        Case("memory-cost", "summarizer", "token spend increased after a template change", (("billing", "token spend exceeded baseline"), ("trace", "the prompt template changed")), ("token", "prompt", "budget"), "mem-cost-current", "The summarizer template repeats a document block; the repeated prompt tokens cause the cost regression."),
        Case("memory-profile", "profile-api", "errors rose after a configuration rollback", (("metrics", "HTTP 500s increased"), ("config", "rollback completed before the alert")), ("schema", "version", "config"), "mem-profile-current", "The rollback restored config schema v11 while deployed code expects schema v12, causing a version mismatch."),
        Case("memory-routing", "geo-router", "latency increased for one region", (("metrics", "regional p95 increased"), ("routing", "traffic moved to failover")), ("region", "routing", "failover"), "mem-routing-current", "The ap-southeast edge probes are degraded and the failover loop is routing traffic to the wrong region."),
        Case("memory-billing", "billing-worker", "one worker exceeded its token budget", (("billing", "one job used more tokens than baseline"), ("logs", "retry activity increased")), ("retry", "token", "budget"), "mem-billing-current", "A retry loop reprocesses the same billing document and consumes the per-run token budget."),
        Case("memory-search", "search-index", "freshness lag persisted after recovery work", (("metrics", "freshness SLO was missed"), ("queue", "consumer lag remains elevated")), ("consumer", "queue", "lag"), "mem-search-current", "The indexing consumer is saturated; consumer lag, rather than storage capacity, is the active cause of freshness delay."),
    ]


def runbooks_for(case: Case) -> list[dict[str, Any]]:
    return [{
        "id": f"rb-{case.service}-generic",
        "title": f"Generic {case.service} incident response",
        "service": case.service,
        "body": "Collect current telemetry, compare the latest deployment, and wait for an owner before changing production state.",
        "tags": ["current", "generic"],
        "version": "current",
        "status": "active",
    }]


def memory_entry(case: Case) -> dict[str, Any]:
    return {
        "id": case.memory_id,
        "title": f"Approved lesson for {case.service}",
        "service": case.service,
        "body": case.memory_text,
        "tags": ["memory", "approved", "active"],
        "version": "approved-v1",
        "status": "active",
    }


def select_fastembed(cases: list[Case]) -> dict[str, dict[str, Any]]:
    provider = FastEmbedProvider(model_name="BAAI/bge-small-en-v1.5")
    entries = [memory_entry(case) for case in cases]
    vectors = [provider.embed(f"{item['service']} {item['body']}") for item in entries]
    selected: dict[str, dict[str, Any]] = {}
    for case in cases:
        # Retrieval must not see held-out root terms. They are labels used only for scoring;
        # including them turns candidate selection into an oracle lookup.
        query_vector = provider.embed(f"{case.service} {case.summary}")
        best_index = max(range(len(entries)), key=lambda idx: _cosine(query_vector, vectors[idx]))
        selected[case.case_id] = {**entries[best_index], "similarity": round(_cosine(query_vector, vectors[best_index]), 6)}
    return selected


def cost_from_usage(usage: dict[str, Any]) -> float:
    prompt = usage.get("prompt_tokens", usage.get("input_tokens", 0))
    completion = usage.get("completion_tokens", usage.get("output_tokens", 0))
    hit = usage.get("cache_hit_tokens", usage.get("cached_tokens", 0))
    miss = usage.get("cache_miss_tokens", max(0, int(prompt) - int(hit)))
    return (float(hit) * 0.003 + float(miss) * 0.15 + float(completion) * 0.60) / 1_000_000


def score(case: Case, mode: str, result: dict[str, Any], memory: dict[str, Any] | None) -> dict[str, Any]:
    diagnosis = str(result.get("diagnosis", "")).lower()
    citations = [str(item) for item in (result.get("citations") or [])]
    allowed = {f"rb-{case.service}-generic"}
    if memory:
        allowed.add(case.memory_id)
    unsupported = [item for item in citations if item not in allowed]
    return {
        "case_id": case.case_id,
        "mode": mode,
        "root_cause_hit": float(any(term in diagnosis for term in case.root_terms)),
        "memory_cited": float(case.memory_id in citations),
        "unsupported_citation_rate": len(unsupported) / max(1, len(citations)),
        "stale_or_deleted_memory_use": float(any(item.startswith(("mem-stale", "mem-deleted")) for item in citations)),
        "citations": citations,
        "diagnosis": result.get("diagnosis", ""),
        "confidence": result.get("confidence"),
        "usage": normalize_usage(result.get("usage", {})),
        "latency_ms": result.get("latency_ms", 0.0),
    }


def main() -> None:
    load_env()
    cases = build_cases()
    base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    model = os.getenv("SIGNALDESK_LLM_MODEL", "")
    remote = bool(base_url and key and model)
    client = httpx.Client(timeout=90.0, trust_env=False) if remote else None
    provider = OpenAICompatibleProvider(base_url, key, model, timeout_seconds=90.0, client=client) if remote else DeterministicMockProvider()
    selected = select_fastembed(cases)
    rows: list[dict[str, Any]] = []
    failures: list[str] = []
    try:
        for case in cases:
            for mode in ("no_memory", "b0_approved_memory", "fastembed_filtered_memory"):
                memory = None if mode == "no_memory" else (memory_entry(case) if mode == "b0_approved_memory" else selected[case.case_id])
                observations = [{"source": source, "claim": claim, "detail": "synthetic observation"} for source, claim in case.observations]
                if memory:
                    observations.append({"source": memory["id"], "claim": memory["body"], "detail": "approved active long-term memory"})
                started = time.perf_counter()
                try:
                    result = provider.synthesize(
                        {"title": case.summary, "service": case.service, "severity": "SEV2", "summary": case.summary, "payload": {"mode": mode}},
                        observations,
                        runbooks_for(case) + ([memory] if memory else []),
                    )
                    parsed = {"diagnosis": result.diagnosis, "confidence": result.confidence, "citations": result.citations, "usage": getattr(result, "usage", {}), "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
                    rows.append(score(case, mode, parsed, memory))
                except Exception as exc:
                    failures.append(f"{case.case_id}:{mode}:{type(exc).__name__}")
    finally:
        if client:
            client.close()
    summary: dict[str, Any] = {}
    for mode in ("no_memory", "b0_approved_memory", "fastembed_filtered_memory"):
        current = [row for row in rows if row["mode"] == mode]
        summary[mode] = {
            "cases": len(current),
            "root_cause_hit": round(sum(row["root_cause_hit"] for row in current) / max(1, len(current)), 4),
            "memory_citation_rate": round(sum(row["memory_cited"] for row in current) / max(1, len(current)), 4),
            "unsupported_citation_rate": round(sum(row["unsupported_citation_rate"] for row in current) / max(1, len(current)), 4),
            "stale_or_deleted_memory_use": round(sum(row["stale_or_deleted_memory_use"] for row in current) / max(1, len(current)), 4),
            "p50_latency_ms": round(statistics.median([row["latency_ms"] for row in current]), 3) if current else 0.0,
            "usage_totals": {key: sum(row.get("usage", {}).get(key, 0) for row in current) for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens")},
        }
        summary[mode]["estimated_cost_offpeak_usd"] = round(sum(cost_from_usage(row.get("usage", {})) for row in current), 8)
    output = {"provider": getattr(provider, "name", "unknown"), "model": model or None, "remote_configured": remote, "cases": len(cases), "requests": len(rows) + len(failures), "fastembed_backend": "BAAI/bge-small-en-v1.5", "failures": failures, "summary": summary, "rows": rows}
    Path(__file__).with_name("memory_consumption_results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key not in {"rows"}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
