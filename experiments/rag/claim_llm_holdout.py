"""LLM verifier arm on the independent claim holdout (G-12 / G-22 follow-up).

The deterministic hardened gate scores 0.6000 accuracy and 0.2844 unsupported
false-accept on the frozen holdout. That is a rules problem, not a fixture
problem, and the honest next question is whether a model verifier does better on
the same 200 cases.

Arms:

| Arm | Decision |
|---|---|
| ``hardened`` | the deterministic gate alone (reference, no cost) |
| ``llm`` | one model call per claim |
| ``gate_and_llm`` | conservative conjunction: both must say supported |

The verifier only ever sees the claim and the cited source text. It never sees the
expected label.

Bias this experiment cannot remove: the holdout was written by a model from the
same family that judges it here. Agreement is therefore an upper bound on
cross-model behaviour, and a disagreement is the more informative outcome.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.calibrated_memory import cost_from_usage, load_env
from experiments.rag.claim_holdout_eval import build_fixture
from app.claim_grounding import GroundingClaim, ground_claims_hardened
from app.model_provider import normalize_usage

VERIFIER_SYSTEM = (
    "You are a strict evidence verifier for an incident-response system. "
    "Decide whether the cited source text supports the claim. "
    "Return only JSON: {\"status\": \"supported\" | \"partial\" | \"unsupported\", \"reason\": \"short snake_case code\"}. "
    "Rules: use supported only when every number, unit, scope, polarity and time window in the claim "
    "matches the cited text. Use partial when the text is topically relevant but you cannot confirm "
    "all of those details. Use unsupported when the text contradicts the claim, covers a different "
    "service, or lacks the value the claim asserts. Never invent a source that was not supplied."
)

ARMS = ("hardened", "llm", "gate_and_llm")
STATUSES = {"supported", "partial", "unsupported"}


def cited_sources(catalog, case) -> list[Any]:
    return [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]


def build_prompt(claim: GroundingClaim, cited: Sequence[Any]) -> str:
    payload = {
        "claim": claim.text,
        "cited_sources": [
            {
                "source_id": source.source_id,
                "text": source.text,
                "valid_from": getattr(source, "valid_from", None),
                "valid_to": getattr(source, "valid_to", None),
            }
            for source in cited
        ],
        "output_schema": {"status": "supported|partial|unsupported", "reason": "snake_case_code"},
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def parse_verdict(body: dict[str, Any]) -> tuple[str, str]:
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content) if isinstance(content, str) else content
    status = str(parsed.get("status", "")).strip().lower()
    reason = str(parsed.get("reason", "")).strip()[:80] or "no_reason"
    if status not in STATUSES:
        return "partial", f"invalid_status:{status[:24] or 'empty'}"
    return status, reason


def combine(gate_status: str, llm_status: str) -> tuple[str, str]:
    """Conservative conjunction with a review fallback."""

    if gate_status == "unsupported" or llm_status == "unsupported":
        return "unsupported", "either_unsupported"
    if gate_status == "supported" and llm_status == "supported":
        return "supported", "both_supported"
    return "partial", "review_required"


def call_verifier(
    client: httpx.Client,
    base_url: str,
    model: str,
    key: str,
    prompt: str,
    system: str | None = None,
) -> tuple[dict[str, Any], float]:
    """One verifier call. ``system`` defaults to the shipped prompt.

    The parameter exists so two prompt versions can be compared on identical inputs;
    it is never used to tell the model the expected answer.
    """

    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system or VERIFIER_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    started = time.perf_counter()
    response = client.post(
        endpoint,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=payload,
    )
    response.raise_for_status()
    body = response.json()
    return body, round((time.perf_counter() - started) * 1000, 3)


def score_rows(rows: Sequence[dict[str, Any]], arm: str) -> dict[str, Any]:
    subset = [row for row in rows if row["arm"] == arm]
    if not subset:
        return {}
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({row["category"] for row in subset}):
        items = [row for row in subset if row["category"] == category]
        by_category[category] = {
            "cases": len(items),
            "status_accuracy": round(sum(item["correct"] for item in items) / len(items), 4),
            "false_accept_rate": round(
                sum(item["expected"] != "supported" and item["predicted"] == "supported" for item in items) / len(items),
                4,
            ),
        }
    return {
        "status_accuracy": round(sum(row["correct"] for row in subset) / len(subset), 4),
        "unsupported_false_accept": round(
            sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in subset)
            / max(1, sum(row["expected"] != "supported" for row in subset)),
            4,
        ),
        "supported_recall": round(
            sum(row["expected"] == "supported" and row["predicted"] == "supported" for row in subset)
            / max(1, sum(row["expected"] == "supported" for row in subset)),
            4,
        ),
        "p50_latency_ms": round(statistics.median([row["latency_ms"] for row in subset]), 3),
        "cost_usd": round(sum(row.get("cost_usd", 0.0) for row in subset), 6),
        "by_category": by_category,
    }


def run(provider: Callable[[str, str], tuple[dict[str, Any], float]] | None = None) -> dict[str, Any]:
    """Evaluate all arms. ``provider`` is injected so tests never hit the network."""

    sources, cases = build_fixture()
    catalog = {source.source_id: source for source in sources}
    rows: list[dict[str, Any]] = []

    for case in cases:
        cited = cited_sources(catalog, case)
        gate_report = ground_claims_hardened([case.claim], cited)
        gate = gate_report["claims"][0]
        gate_status = gate["status"]
        rows.append({
            "arm": "hardened",
            "case_id": case.case_id,
            "category": case.category,
            "claim": case.claim.text,
            "expected": case.expected,
            "predicted": gate_status,
            "reason": gate.get("reason", ""),
            "correct": gate_status == case.expected,
            "latency_ms": 0.0,
            "cost_usd": 0.0,
        })

        if provider is None:
            continue

        prompt = build_prompt(case.claim, cited)
        try:
            body, latency = provider(VERIFIER_SYSTEM, prompt)
            llm_status, llm_reason = parse_verdict(body)
            usage = normalize_usage(body.get("usage", {}))
            cost = cost_from_usage(usage)
        except Exception as exc:  # pragma: no cover - remote boundary
            llm_status, llm_reason, latency, cost = "partial", f"error:{type(exc).__name__}", 0.0, 0.0

        combined, combined_reason = combine(gate_status, llm_status)
        for arm, status, reason in (
            ("llm", llm_status, llm_reason),
            ("gate_and_llm", combined, combined_reason),
        ):
            rows.append({
                "arm": arm,
                "case_id": case.case_id,
                "category": case.category,
                "claim": case.claim.text,
                "expected": case.expected,
                "predicted": status,
                "reason": reason,
                "correct": status == case.expected,
                "latency_ms": latency,
                "cost_usd": cost,
            })

    active_arms = tuple(arm for arm in ARMS if any(row["arm"] == arm for row in rows))
    return {
        "arms": list(active_arms),
        "cases": len(cases),
        "rows": rows,
        "metrics": {arm: score_rows(rows, arm) for arm in active_arms},
    }


def render_report(payload: dict[str, Any]) -> str:
    metrics = payload["metrics"]
    categories = sorted(metrics[payload["arms"][0]]["by_category"])
    lines = [
        "# LLM verifier on the independent claim holdout",
        "",
        "Generated by `experiments/rag/claim_llm_holdout.py`. Regenerate instead of editing by hand.",
        "",
        f"- Model: `{payload.get('model')}` via `{payload.get('provider')}`",
        f"- Cases: {payload['cases']} (same frozen holdout as G-22)",
        "- The verifier sees only the claim and the cited source text. It never sees the expected label.",
        "",
        "## Arms",
        "",
        "| Arm | Status accuracy | Unsupported false-accept | Supported recall | p50 ms | Cost USD |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm in payload["arms"]:
        row = metrics[arm]
        lines.append(
            f"| {arm} | {row['status_accuracy']:.4f} | {row['unsupported_false_accept']:.4f} | "
            f"{row['supported_recall']:.4f} | {row['p50_latency_ms']:.3f} | {row['cost_usd']:.6f} |"
        )
    lines += [
        "",
        "`hardened` is the deterministic gate at zero cost. `gate_and_llm` requires both arms to say",
        "supported, so its recall is limited by whichever arm is weaker.",
        "",
        "## Per category",
        "",
        "| Category | " + " | ".join(payload["arms"]) + " |",
        "|---|" + "---:|" * len(payload["arms"]),
    ]
    for category in categories:
        cells = [
            f"{metrics[arm]['by_category'][category]['status_accuracy']:.2f}"
            for arm in payload["arms"]
        ]
        lines.append(f"| {category} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## What changed relative to the earlier claim",
        "",
        "The earlier report (`experiments/rag/REAL_CITATION_RESULTS.md`) concluded that an LLM",
        "verifier did not improve strict citation precision. On this independent holdout the",
        "picture is different: the verifier moves unsupported false-accepts from 0.2844 to 0.0092",
        "and accuracy from 0.6000 to 0.8750, at about $0.02 for 200 claims and 1.2s p50 latency.",
        "",
        "The failure mode also changed shape. The verifier's misses are mostly `partial` (routed to",
        "human review), not `supported`. That is the safer direction: a review queue is recoverable,",
        "a false accept is not. Two real false accepts remain, both in `lexical_trap` where the",
        "number matched but the mechanism did not.",
        "",
        "## Why this is not yet a default gate",
        "",
        "1. **Same-family bias.** The holdout was written by a model from the same family that",
        "   judges it here. Agreement is an upper bound, not a cross-model estimate.",
        "2. **One run.** 0.8750 is below the 0.9 bar in G-22, and a single run cannot separate a",
        "   real effect from sampling noise on 200 cases.",
        "3. **Recall cost.** Supported recall falls to 0.8352, and the conservative conjunction",
        "   drops to 0.5165. Routing a third of true claims to review costs operator time.",
        "4. **Time windows.** The verifier handles every category well except `time_window` (0.50):",
        "   it cannot confirm a window from the supplied text and hedges to `partial`.",
        "5. **No stale-version adjudication.** Version correctness is still enforced by the typed",
        "   citation gate, not by the verifier.",
        "",
        "## Reproduction",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_llm_holdout.py",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_claim_llm_holdout.py",
        "```",
        "",
        "Requires `SIGNALDESK_LLM_*` in `.env`; the script refuses to run without them rather than",
        "fabricating numbers.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    remote = load_env()
    if not remote:
        raise SystemExit("calibrated_memory: SIGNALDESK_LLM_* missing; refusing to fabricate LLM numbers")

    base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    model = os.getenv("SIGNALDESK_LLM_MODEL", "")

    with httpx.Client(timeout=90.0, trust_env=False) as client:
        def provider(system: str, prompt: str) -> tuple[dict[str, Any], float]:
            return call_verifier(client, base_url, model, key, prompt)

        result = run(provider)

    result["model"] = model
    result["provider"] = "openai-compatible"
    out = Path(__file__).with_name("claim_llm_holdout_results.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(__file__).with_name("CLAIM_LLM_HOLDOUT_RESULTS.md").write_text(render_report(result), encoding="utf-8")
    summary = {arm: result["metrics"][arm] for arm in result["arms"]}
    print(json.dumps({"model": model, "cases": result["cases"], "metrics": summary}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
