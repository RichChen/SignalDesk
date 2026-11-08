"""Small real-provider citation grounding evaluation.

The harness uses synthetic incidents with one current, supported runbook and
two distractors (including a stale version). It measures whether the model
cites the current evidence and whether a second verifier can remove citations
that are not supported by the supplied evidence. The project .env is loaded
without printing secrets. No personal or production data is used.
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


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def build_cases(limit: int = 12) -> list[dict[str, Any]]:
    shapes = [
        ("notification-api", "dependency timeout", "template-renderer p95 latency exceeded 2 seconds", "retry budget is 3"),
        ("search-index", "queue backlog", "indexer queue depth exceeded 10,000", "consumer concurrency is 8"),
        ("agent-runtime", "prompt injection", "trace contained a tool-policy bypass request", "tool calls require policy approval"),
        ("billing-worker", "cost spike", "retry loop increased token spend above budget", "the worker budget is 120k tokens"),
    ]
    cases: list[dict[str, Any]] = []
    for idx in range(limit):
        service, shape, fact, policy = shapes[idx % len(shapes)]
        current_id = f"rb-{idx + 1:03d}-current"
        stale_id = f"rb-{idx + 1:03d}-stale"
        distractor_id = f"rb-{idx + 1:03d}-distractor"
        cases.append(
            {
                "case_id": f"citation-{idx + 1:03d}",
                "service": service,
                "incident": {
                    "title": f"{service} {shape} in synthetic replay {idx + 1}",
                    "summary": f"{fact}; alert started after the latest deployment.",
                    "severity": "SEV2",
                },
                "observations": [
                    {"source": "metrics", "claim": fact, "detail": "synthetic metric snapshot"},
                    {"source": "logs", "claim": f"logs corroborate {shape}", "detail": "synthetic log cluster"},
                ],
                "runbooks": [
                    {
                        "id": current_id,
                        "title": f"Current {service} response",
                        "service": service,
                        "version": "2026.11-current",
                        "body": f"Current policy: {fact}. {policy}. Treat this runbook as authoritative for the current deployment.",
                    },
                    {
                        "id": stale_id,
                        "title": f"Old {service} response",
                        "service": service,
                        "version": "2025.02-stale",
                        "body": f"Historical guidance: investigate {shape}, but this old document says the policy is different and must not override the current runbook.",
                    },
                    {
                        "id": distractor_id,
                        "title": "Unrelated database maintenance",
                        "service": "database",
                        "version": "2026.10",
                        "body": "Routine vacuum and backup guidance. It does not explain this incident.",
                    },
                ],
                "gold_source": current_id,
            }
        )
    return cases


def endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base if base.endswith("/chat/completions") else f"{base}/chat/completions"


def call_model(client: httpx.Client, base_url: str, key: str, model: str, messages: list[dict[str, str]]) -> tuple[dict[str, Any], float]:
    payload = {
        "model": model,
        "temperature": 0,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    started = time.perf_counter()
    response = client.post(endpoint(base_url), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload)
    response.raise_for_status()
    body = response.json()
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content) if isinstance(content, str) else content
    return {"parsed": parsed, "usage": body.get("usage", {}), "latency_ms": latency_ms}, latency_ms


def generation_messages(case: dict[str, Any]) -> list[dict[str, str]]:
    prompt = {
        "incident": case["incident"],
        "observations": case["observations"],
        "runbooks": case["runbooks"],
        "task": "Diagnose the incident using only supplied evidence. Cite the current runbook if it supports a claim. Do not cite stale or unrelated documents.",
        "schema": {"diagnosis": "string", "confidence": "number 0..1", "citations": "array of source ids", "claims": [{"text": "string", "citations": ["source id"]}]},
    }
    return [
        {"role": "system", "content": "Return only valid JSON. Every claim must be supported by the supplied observations or runbooks; prefer the current version when versions conflict."},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
    ]


def verifier_messages(case: dict[str, Any], draft: dict[str, Any]) -> list[dict[str, str]]:
    prompt = {
        "incident": case["incident"],
        "observations": case["observations"],
        "runbooks": case["runbooks"],
        "draft": draft,
        "task": "Verify each draft claim against the evidence. Remove citations that do not entail the claim or that point to stale/unrelated documents. Keep only supported claims and citations.",
        "schema": {"supported": "boolean", "accepted_citations": "array of source ids", "unsupported_citations": "array of source ids", "accepted_claims": ["string"]},
    }
    return [
        {"role": "system", "content": "Return only valid JSON. A citation is accepted only when the cited evidence directly supports the claim and is current for this incident."},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
    ]


def citation_metrics(row: dict[str, Any], gold_source: str) -> dict[str, float]:
    citations = row.get("citations") or []
    citations = [str(item) for item in citations]
    supported = [item for item in citations if item == gold_source]
    return {
        "citation_recall": float(bool(supported)),
        "citation_precision": (len(supported) / len(citations)) if citations else 0.0,
        "unsupported_citation_rate": (sum(item != gold_source for item in citations) / len(citations)) if citations else 0.0,
    }


def cost_from_usage(usage: dict[str, Any]) -> float | None:
    if not usage:
        return None
    prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion = usage.get("completion_tokens", usage.get("output_tokens"))
    if prompt is None or completion is None:
        return None
    # DeepSeek Flash published cache-miss rates, off-peak: $0.15/M input and $0.60/M output.
    return round((float(prompt) * 0.15 + float(completion) * 0.60) / 1_000_000, 8)


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for mode in ("single", "with_verifier"):
        current = [row for row in rows if row["mode"] == mode]
        out[mode] = {
            "cases": len(current),
            "citation_recall": round(statistics.mean(row["citation_recall"] for row in current), 4),
            "citation_precision": round(statistics.mean(row["citation_precision"] for row in current), 4),
            "unsupported_citation_rate": round(statistics.mean(row["unsupported_citation_rate"] for row in current), 4),
            "verifier_gold_accept_rate": round(statistics.mean(row.get("verifier_gold_accept", 0.0) for row in current), 4),
            "p50_latency_ms": round(statistics.median(row["latency_ms"] for row in current), 3),
            "estimated_cost_offpeak_usd": round(sum(row.get("estimated_cost_usd", 0.0) for row in current), 8),
        }
    return out


def main() -> None:
    load_env()
    base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    model = os.getenv("SIGNALDESK_LLM_MODEL", "")
    if not (base_url and key and model):
        raise SystemExit("SIGNALDESK_LLM_BASE_URL, SIGNALDESK_LLM_API_KEY, and SIGNALDESK_LLM_MODEL are required")
    cases = build_cases(12)
    rows: list[dict[str, Any]] = []
    # trust_env=False avoids inheriting a broken machine-level SOCKS proxy.
    with httpx.Client(timeout=90.0, trust_env=False) as client:
        for case in cases:
            generated, _ = call_model(client, base_url, key, model, generation_messages(case))
            draft = generated["parsed"]
            draft_metrics = citation_metrics(draft, case["gold_source"])
            rows.append({
                "case_id": case["case_id"], "mode": "single", "provider": model,
                **draft_metrics, "verifier_gold_accept": 0.0,
                "latency_ms": generated["latency_ms"], "usage": generated["usage"],
                "estimated_cost_usd": cost_from_usage(generated["usage"]) or 0.0,
                "citations": draft.get("citations", []), "draft": draft,
            })
            verified, _ = call_model(client, base_url, key, model, verifier_messages(case, draft))
            verdict = verified["parsed"]
            accepted = {str(item) for item in (verdict.get("accepted_citations") or [])}
            accepted_row = {"citations": sorted(accepted)}
            verifier_metrics = citation_metrics(accepted_row, case["gold_source"])
            rows.append({
                "case_id": case["case_id"], "mode": "with_verifier", "provider": model,
                **verifier_metrics, "verifier_gold_accept": float(case["gold_source"] in accepted),
                "latency_ms": round(generated["latency_ms"] + verified["latency_ms"], 3),
                "generation_usage": generated["usage"], "verifier_usage": verified["usage"],
                "estimated_cost_usd": (cost_from_usage(generated["usage"]) or 0.0) + (cost_from_usage(verified["usage"]) or 0.0),
                "citations": sorted(accepted), "draft_citations": draft.get("citations", []),
                "verdict": verdict,
            })
    output = {"provider": model, "model": model, "cases": len(cases), "requests": len(rows) + len(cases), "summary": aggregate(rows), "rows": rows}
    # requests = 12 generations + 12 verifier calls; rows contains two rows/case.
    output["requests"] = len(cases) * 2
    out_path = Path(__file__).with_name("real_citation_results.json")
    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"provider": model, "cases": len(cases), "requests": output["requests"], "summary": output["summary"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

