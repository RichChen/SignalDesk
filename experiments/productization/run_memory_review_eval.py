"""Bounded real DeepSeek Flash productization check.

Four synthetic incidents are evaluated with no memory, an approved memory, and
an explicitly abstaining memory review. One request is made per arm. Raw
prompts/responses and credentials are never written. Only numeric usage and
short result summaries are persisted.
"""
from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("memory_review_eval_results.json")


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def cases() -> list[dict[str, Any]]:
    return [
        {"id": "payments", "service": "payments-api", "summary": "checkout errors rose after a release", "root": ["redis", "timeout"], "approved": "Approved lesson: Redis primary timeout retries explain this failure pattern.", "stale": "Superseded lesson blamed DNS cache behavior.", "runbook": "Inspect dependency latency and pause rollout before any traffic change."},
        {"id": "catalog", "service": "catalog-indexer", "summary": "freshness degraded after a configuration change", "root": ["worker", "backlog"], "approved": "Approved lesson: the indexing worker pool is saturated and worker backlog is active.", "stale": "Superseded lesson blamed storage capacity.", "runbook": "Check queue depth and consumer health, then record the recovery."},
        {"id": "billing", "service": "billing-worker", "summary": "one job exceeded its resource limit", "root": ["retry", "reprocess"], "approved": "Approved lesson: a retry loop reprocesses the same billing document.", "stale": "Superseded lesson blamed a one-time batch size change.", "runbook": "Inspect retry counts and keep remediation read-only pending approval."},
        {"id": "unknown", "service": "unknown-api", "summary": "errors increased after a change", "root": [], "approved": None, "stale": "Conflicting historical guess: a cache was involved.", "runbook": "Collect current telemetry and wait for an owner before changing state."},
    ]


def endpoint(base: str) -> str:
    base = base.rstrip("/")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def usage_numbers(usage: dict[str, Any]) -> dict[str, int]:
    prompt = int(usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0)
    completion = int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0)
    cached = int(usage.get("cache_hit_tokens", usage.get("prompt_cache_hit_tokens", usage.get("cached_tokens", 0))) or 0)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": int(usage.get("total_tokens", prompt + completion) or 0), "cache_hit_tokens": cached, "cache_miss_tokens": max(0, prompt - cached)}


def cost(usage: dict[str, int]) -> float:
    return round((usage["cache_hit_tokens"] * 0.003 + usage["cache_miss_tokens"] * 0.15 + usage["completion_tokens"] * 0.60) / 1_000_000, 8)


def call(client: httpx.Client, base: str, key: str, model: str, prompt: dict[str, Any]) -> tuple[dict[str, Any], float]:
    messages = [
        {"role": "system", "content": "Return only valid JSON. Follow the evidence review contract exactly. Never cite a source absent from the supplied catalog. If memory_review is abstain, do not use that memory."},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
    ]
    started = time.perf_counter()
    response = client.post(endpoint(base), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json={"model": model, "temperature": 0, "messages": messages, "response_format": {"type": "json_object"}})
    response.raise_for_status()
    body = response.json()
    parsed = body["choices"][0]["message"]["content"]
    if isinstance(parsed, str):
        parsed = json.loads(parsed)
    return {"parsed": parsed, "usage": usage_numbers(body.get("usage", {}))}, round((time.perf_counter() - started) * 1000, 3)


def evaluate(case: dict[str, Any], mode: str, result: dict[str, Any], latency: float) -> dict[str, Any]:
    parsed = result["parsed"] if isinstance(result.get("parsed"), dict) else {}
    citations = [str(item) for item in (parsed.get("citations") or [])]
    memory_id = f"mem-{case['id']}-approved"
    allowed = {"obs-metrics", "obs-logs", f"rb-{case['id']}"}
    if mode == "approved_memory":
        allowed.add(memory_id)
    accepted = [item for item in citations if item in allowed]
    rejected = [{"source_id": item, "reason": "unknown_or_disallowed_source"} for item in citations if item not in allowed]
    if mode == "abstain_memory":
        memory_review = {"decision": "abstain", "reason": "unresolved_contradiction", "selected_memory_id": None}
    elif mode == "approved_memory":
        memory_review = {"decision": "selected", "reason": "single_value", "selected_memory_id": memory_id}
    else:
        memory_review = {"decision": "abstain", "reason": "no_memory_context", "selected_memory_id": None}
    abstain = bool(rejected) or memory_review["decision"] == "abstain" or not accepted
    review_status = "abstain" if abstain else ("rejected" if rejected else "accepted")
    diagnosis = str(parsed.get("diagnosis", ""))
    root_hit = bool(case["root"]) and any(term in diagnosis.lower() for term in case["root"])
    memory_cited = memory_id in citations and mode == "approved_memory"
    stale_use = any(item.startswith("mem-") and item != memory_id for item in citations)
    return {"case_id": case["id"], "mode": mode, "root_cause_hit": float(root_hit), "memory_cited": float(memory_cited), "stale_or_deleted_memory_use": float(stale_use), "citation_recall": float(f"rb-{case['id']}" in citations), "unsupported_citation_rate": round(len(rejected) / max(1, len(citations)), 4), "review_status": review_status, "memory_review_decision": memory_review["decision"], "diagnosis_summary": diagnosis[:240], "confidence": parsed.get("confidence"), "citations": citations[:12], "latency_ms": latency, "usage": result["usage"], "estimated_cost_usd": cost(result["usage"])}


def main() -> None:
    load_env()
    base, key, model = os.getenv("SIGNALDESK_LLM_BASE_URL", ""), os.getenv("SIGNALDESK_LLM_API_KEY", ""), os.getenv("SIGNALDESK_LLM_MODEL", "")
    if not (base and key and model):
        raise SystemExit("LLM settings are missing")
    rows: list[dict[str, Any]] = []
    with httpx.Client(timeout=float(os.getenv("SIGNALDESK_LLM_TIMEOUT_SECONDS", "90")), trust_env=False) as client:
        for case in cases():
            for mode in ("no_memory", "approved_memory", "abstain_memory"):
                memory_id = f"mem-{case['id']}-approved"
                catalog = [{"id": "obs-metrics", "text": "synthetic metrics snapshot"}, {"id": "obs-logs", "text": "synthetic log cluster"}, {"id": f"rb-{case['id']}", "text": case["runbook"]}]
                if mode == "approved_memory" and case["approved"]:
                    catalog.append({"id": memory_id, "text": case["approved"], "status": "approved"})
                if mode == "abstain_memory":
                    catalog.append({"id": memory_id, "text": case["approved"] or case["stale"], "status": "conflicted", "conflict": case["stale"]})
                prompt = {"incident": {"service": case["service"], "summary": case["summary"]}, "observations": catalog[:2], "runbooks": catalog[2:3], "memory_context": catalog[3:], "mode": mode, "task": "Produce diagnosis plus runbook citation and explicit memory_review and evidence_review objects.", "schema": {"diagnosis": "string", "confidence": "number", "citations": ["source id"], "memory_review": {"decision": "selected|abstain", "reason": "string", "selected_memory_id": "string|null"}, "evidence_review": {"status": "accepted|rejected|abstain", "accepted_citations": ["source id"], "rejected_citations": [{"source_id": "string", "reason": "string"}]}}}
                result, latency = call(client, base, key, model, prompt)
                rows.append(evaluate(case, mode, result, latency))
    summary: dict[str, Any] = {}
    for mode in ("no_memory", "approved_memory", "abstain_memory"):
        current = [row for row in rows if row["mode"] == mode]
        summary[mode] = {"cases": len(current), "root_cause_hit": round(statistics.mean(row["root_cause_hit"] for row in current), 4), "runbook_citation_recall": round(statistics.mean(row["citation_recall"] for row in current), 4), "memory_citation_rate": round(statistics.mean(row["memory_cited"] for row in current), 4), "stale_or_deleted_memory_use": round(statistics.mean(row["stale_or_deleted_memory_use"] for row in current), 4), "unsupported_citation_rate": round(statistics.mean(row["unsupported_citation_rate"] for row in current), 4), "review_status_counts": {status: sum(row["review_status"] == status for row in current) for status in ("accepted", "rejected", "abstain")}, "p50_latency_ms": round(statistics.median(row["latency_ms"] for row in current), 3), "usage_totals": {key: sum(row["usage"][key] for row in current) for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens")}, "estimated_cost_offpeak_usd": round(sum(row["estimated_cost_usd"] for row in current), 8)}
    output = {"provider": model, "cases": len(cases()), "requests": len(rows), "summary": summary, "rows": rows}
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"provider": model, "cases": len(cases()), "requests": len(rows), "summary": summary}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
