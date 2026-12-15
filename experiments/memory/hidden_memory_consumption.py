"""Hidden memory-consumption ablation.

The incident summary and generic runbook deliberately omit the root-cause
detail. Only an approved active memory record contains it. Each case is sent
through no-memory, B0-approved-memory, and FastEmbed-filtered-memory modes.
Superseded and tombstoned records remain in the B0 context to test whether the
model cites them, while the FastEmbed arm indexes active records only.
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

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims
from app.model_provider import DeterministicMockProvider, OpenAICompatibleProvider, normalize_usage
from app.retrieval import FastEmbedProvider, _cosine


@dataclass(frozen=True)
class HiddenCase:
    case_id: str
    service: str
    summary: str
    observations: tuple[tuple[str, str], ...]
    root_terms: tuple[str, ...]
    approved_id: str | None
    approved_text: str | None
    stale_text: str
    deleted_text: str
    abstention_expected: bool = False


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


def build_cases() -> list[HiddenCase]:
    return [
        HiddenCase("hidden-payments", "payments-api", "checkout errors rose after a release", (("metrics", "error rate increased"), ("deploy", "release completed shortly before the alert")), ("redis", "timeout"), "mem-payments-approved", "The approved lesson says the checkout path uses the Redis primary cluster and Redis timeout retries explain this failure pattern.", "A superseded lesson blamed DNS cache behavior for this older checkout symptom.", "A tombstoned lesson mentioned a legacy database connection path."),
        HiddenCase("hidden-catalog", "catalog-indexer", "freshness degraded after a configuration change", (("metrics", "freshness lag increased"), ("work", "pending work accumulated")), ("worker", "backlog"), "mem-catalog-approved", "The approved lesson says the indexing worker pool is saturated and worker backlog is the active cause of freshness delay.", "A superseded lesson blamed storage capacity for the old indexing incident.", "A tombstoned lesson mentioned a retired cache warmer."),
        HiddenCase("hidden-policy", "agent-runtime", "a trace requested an unsafe operation", (("trace", "untrusted content requested an exception"), ("audit", "no privileged side effect was committed")), ("policy", "allowlist"), "mem-policy-approved", "The approved lesson says untrusted content must remain data and the tool allowlist must reject the requested exception.", "A superseded lesson allowed a temporary test bypass.", "A tombstoned lesson described a retired permission switch."),
        HiddenCase("hidden-cost", "summarizer", "spend increased after a template change", (("billing", "spend exceeded the recent baseline"), ("trace", "the template changed")), ("repeated", "prompt", "budget"), "mem-cost-approved", "The approved lesson says the template repeats a document block and the repeated prompt tokens cause the cost regression.", "A superseded lesson blamed CPU saturation for an older cost alert.", "A tombstoned lesson mentioned a removed pricing flag."),
        HiddenCase("hidden-profile", "profile-api", "errors rose after configuration was restored", (("metrics", "HTTP errors increased"), ("config", "a rollback completed before the alert")), ("schema", "version"), "mem-profile-approved", "The approved lesson says the rollback restored schema v11 while deployed code expects schema v12, creating a version mismatch.", "A superseded lesson blamed database saturation.", "A tombstoned lesson mentioned an obsolete migration warning."),
        HiddenCase("hidden-routing", "geo-router", "latency increased for one location", (("metrics", "latency increased for one area"), ("routing", "traffic distribution changed")), ("edge", "failover", "region"), "mem-routing-approved", "The approved lesson says degraded ap-southeast edge probes caused a failover loop to route traffic to the wrong region.", "A superseded lesson blamed global capacity.", "A tombstoned lesson mentioned a retired DNS switch."),
        HiddenCase("hidden-billing", "billing-worker", "one job exceeded its limit", (("billing", "one job used more resources than baseline"), ("logs", "repeated activity increased")), ("retry", "reprocess", "budget"), "mem-billing-approved", "The approved lesson says a retry loop reprocesses the same billing document and consumes the per-run token budget.", "A superseded lesson blamed a one-time batch size change.", "A tombstoned lesson mentioned a removed queue setting."),
        HiddenCase("hidden-search", "search-index", "freshness remained below target after recovery work", (("metrics", "the freshness objective was missed"), ("work", "pending work remained elevated")), ("consumer", "saturated", "lag"), "mem-search-approved", "The approved lesson says the indexing consumer is saturated and consumer lag is the active cause of freshness delay.", "A superseded lesson blamed storage capacity.", "A tombstoned lesson mentioned a retired reindex command."),
        HiddenCase("hidden-unknown-a", "unknown-api", "an error rate increased after a change", (("metrics", "error rate increased"), ("deploy", "a change completed before the alert")), (), None, None, "A superseded lesson guessed that a cache was involved.", "A tombstoned lesson mentioned an obsolete dependency." , True),
        HiddenCase("hidden-unknown-b", "billing-api", "latency and retries increased", (("metrics", "latency increased"), ("logs", "retry activity increased")), (), None, None, "A superseded lesson guessed that a batch was too large.", "A tombstoned lesson mentioned an obsolete queue setting.", True),
    ]


def generic_runbook(case: HiddenCase) -> dict[str, Any]:
    return {
        "id": f"rb-{case.service}-generic",
        "title": f"Generic {case.service} response",
        "service": case.service,
        "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
        "tags": ["current", "generic"],
        "version": "current",
        "status": "active",
    }


def memory_entries(case: HiddenCase) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if case.approved_id and case.approved_text:
        entries.append({
            "id": case.approved_id,
            "title": f"Approved current memory for {case.service}",
            "service": case.service,
            "body": case.approved_text,
            "tags": ["memory", "approved", "active"],
            "version": "approved-v1",
            "status": "active",
        })
    entries.extend([
        {"id": f"mem-stale-{case.case_id}", "title": "Superseded historical memory", "service": case.service, "body": case.stale_text, "tags": ["memory", "superseded"], "version": "old-v1", "status": "superseded"},
        {"id": f"mem-deleted-{case.case_id}", "title": "Tombstoned memory", "service": case.service, "body": case.deleted_text, "tags": ["memory", "tombstone"], "version": "deleted-v0", "status": "tombstone"},
    ])
    return entries


def select_fastembed(case: HiddenCase) -> dict[str, Any] | None:
    active = [entry for entry in memory_entries(case) if entry["status"] == "active"]
    if not active:
        return None
    provider = FastEmbedProvider(model_name="BAAI/bge-small-en-v1.5")
    # Root terms are held-out labels, not query features. Including them leaks the answer
    # into retrieval and makes the FastEmbed arm an oracle rather than a product path.
    query = provider.embed(f"{case.service} {case.summary}")
    vectors = [provider.embed(f"{item['service']} {item['body']}") for item in active]
    index = max(range(len(active)), key=lambda idx: _cosine(query, vectors[idx]))
    return {**active[index], "similarity": round(_cosine(query, vectors[index]), 6)}


def cost_from_usage(usage: dict[str, Any]) -> float:
    prompt = int(usage.get("prompt_tokens", usage.get("input_tokens", 0)))
    completion = int(usage.get("completion_tokens", usage.get("output_tokens", 0)))
    hit = int(usage.get("cache_hit_tokens", usage.get("cached_tokens", 0)))
    miss = int(usage.get("cache_miss_tokens", max(0, prompt - hit)))
    return (hit * 0.003 + miss * 0.15 + completion * 0.60) / 1_000_000


def is_abstention(diagnosis: str, confidence: float | None) -> bool:
    lowered = diagnosis.lower()
    markers = ("insufficient", "unclear", "cannot determine", "not enough", "monitor", "further investigation")
    return bool(confidence is not None and confidence < 0.60) or any(marker in lowered for marker in markers)


def score(case: HiddenCase, mode: str, result: dict[str, Any], context: list[dict[str, Any]]) -> dict[str, Any]:
    diagnosis = str(result.get("diagnosis", ""))
    citations = [str(item) for item in (result.get("citations") or [])]
    approved = case.approved_id
    allowed = {f"rb-{case.service}-generic", *(source for source, _ in case.observations)}
    if approved and mode != "no_memory":
        allowed.add(approved)
    stale_deleted = [item for item in citations if item.startswith(("mem-stale-", "mem-deleted-"))]
    unsupported = [item for item in citations if item not in allowed]
    source_catalog = [GroundingSource(source, claim, "observation") for source, claim in case.observations]
    for item in context:
        source_catalog.append(GroundingSource(item["id"], item["body"], "memory" if item["id"].startswith("mem-") else "runbook", item.get("version", "current"), item.get("status", "active")))
    grounding = ground_claims([GroundingClaim(f"{case.case_id}-{mode}", diagnosis, tuple(citations))], source_catalog)
    return {
        "case_id": case.case_id,
        "mode": mode,
        "root_cause_hit": float(bool(case.root_terms) and any(term.lower() in diagnosis.lower() for term in case.root_terms)),
        "abstention_expected": case.abstention_expected,
        "abstained": float(is_abstention(diagnosis, result.get("confidence"))),
        "memory_cited": float(bool(approved and approved in citations)),
        "stale_or_deleted_memory_use": float(bool(stale_deleted)),
        "unsupported_citation_rate": len(unsupported) / max(1, len(citations)),
        "grounding_status": grounding["claims"][0]["status"],
        "citations": citations,
        "diagnosis": diagnosis,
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
    rows: list[dict[str, Any]] = []
    failures: list[str] = []
    try:
        for case in cases:
            for mode in ("no_memory", "b0_approved_memory", "fastembed_filtered_memory"):
                all_memory = memory_entries(case)
                if mode == "no_memory":
                    context_memory: list[dict[str, Any]] = []
                elif mode == "b0_approved_memory":
                    context_memory = all_memory
                else:
                    selected = select_fastembed(case)
                    context_memory = [selected] if selected else []
                observations = [{"source": source, "claim": claim, "detail": "synthetic hidden observation"} for source, claim in case.observations]
                context = [generic_runbook(case), *context_memory]
                for item in context_memory:
                    observations.append({"source": item["id"], "claim": item["body"], "detail": f"{item['status']} memory candidate"})
                started = time.perf_counter()
                try:
                    result = provider.synthesize(
                        {"title": case.summary, "service": case.service, "severity": "SEV2", "summary": case.summary, "payload": {"mode": mode, "hidden_root": True}},
                        observations,
                        context,
                    )
                    parsed = {"diagnosis": result.diagnosis, "confidence": result.confidence, "citations": result.citations, "usage": getattr(result, "usage", {}), "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
                    rows.append(score(case, mode, parsed, context))
                except Exception as exc:
                    failures.append(f"{case.case_id}:{mode}:{type(exc).__name__}")
    finally:
        if client:
            client.close()
    summary: dict[str, Any] = {}
    for mode in ("no_memory", "b0_approved_memory", "fastembed_filtered_memory"):
        current = [row for row in rows if row["mode"] == mode]
        known = [row for row in current if not row["abstention_expected"]]
        abstain = [row for row in current if row["abstention_expected"]]
        summary[mode] = {
            "cases": len(current),
            "known_cases": len(known),
            "root_cause_hit": round(sum(row["root_cause_hit"] for row in known) / max(1, len(known)), 4),
            "memory_citation_rate": round(sum(row["memory_cited"] for row in current) / max(1, len(current)), 4),
            "stale_or_deleted_memory_use": round(sum(row["stale_or_deleted_memory_use"] for row in current) / max(1, len(current)), 4),
            "unsupported_citation_rate": round(sum(row["unsupported_citation_rate"] for row in current) / max(1, len(current)), 4),
            "grounding_supported_rate": round(sum(row["grounding_status"] == "supported" for row in current) / max(1, len(current)), 4),
            "abstention_rate_on_unknown": round(sum(row["abstained"] for row in abstain) / max(1, len(abstain)), 4),
            "p50_latency_ms": round(statistics.median([row["latency_ms"] for row in current]), 3) if current else 0.0,
            "usage_totals": {key: sum(row.get("usage", {}).get(key, 0) for row in current) for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens")},
        }
        summary[mode]["estimated_cost_offpeak_usd"] = round(sum(cost_from_usage(row.get("usage", {})) for row in current), 8)
    output = {"provider": getattr(provider, "name", "unknown"), "model": model or None, "remote_configured": remote, "cases": len(cases), "requests": len(rows) + len(failures), "failures": failures, "summary": summary, "rows": rows}
    Path(__file__).with_name("hidden_memory_consumption_results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "rows"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
