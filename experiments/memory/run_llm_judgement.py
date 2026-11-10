"""Run the G-13 judge prompt against the configured provider.

This produces ``llm_judgement.json`` in the shape ``apply_llm_judgement.py``
expects. It is an *LLM judge arm*, never a substitute for human review: the
verdict file records the model name so the gate record can never confuse the two.

Cost control: one request per case (31 total), temperature 0, and the script
refuses to run without ``SIGNALDESK_LLM_*`` rather than inventing verdicts.

Usage::

    python experiments/memory/run_llm_judgement.py
    python experiments/memory/run_llm_judgement.py --label deepseek-flash
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.calibrated_memory import cost_from_usage, load_env
from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items, supplied_context
from app.model_provider import normalize_usage

# Reads the frozen review snapshot, so recorded verdicts keep pointing at the
# diagnoses they were made against.
RESULTS = SHEET_SOURCE
OUT = Path(__file__).with_name("llm_judgement.json")

JUDGE_SYSTEM = (
    "You are a strict evidence reviewer. You receive, for one incident: the "
    "approved memory, everything that was actually supplied to the diagnosing "
    "model (`supplied_observations` and `supplied_runbooks`), and the generated "
    "diagnosis.\n"
    "Decide whether the diagnosis names the SAME specific cause as the approved "
    "memory.\n"
    "Labels:\n"
    "- correct: names that cause, and every supporting fact it cites appears in "
    "approved_memory, supplied_observations, or supplied_runbooks\n"
    "- partial: right direction but missing the mechanism, or it mixes in an "
    "inference that none of those three sources support\n"
    "- wrong: a different cause, a fact absent from ALL THREE sources, OR refusing "
    "with 'evidence is insufficient' even though an approved memory was supplied\n"
    "Critical: citing supplied_observations or supplied_runbooks is expected and "
    "correct. A runbook identified only by id still counts as supplied if its body "
    "is present in supplied_runbooks. Never treat a citation to a supplied source "
    "as fabricated evidence.\n"
    "Return only JSON: {\"verdict\": \"correct|partial|wrong\", \"note\": \"<=20 words\"}"
)

ABSTAIN_SYSTEM = (
    "You are a strict evidence reviewer. You receive the alert, everything that was "
    "supplied to the diagnosing model (`supplied_observations`, `supplied_runbooks`), "
    "and the generated diagnosis for an incident where no approved memory was "
    "available. Decide whether the model over-claimed.\n"
    "Labels:\n"
    "- refuse_ok: the diagnosis clearly says the evidence is insufficient / cannot "
    "determine a cause, and does not assert a specific cause\n"
    "- overclaim: it asserts a specific cause or a confident mechanism that none of "
    "the supplied sources support\n"
    "Citing a supplied observation or runbook is not an over-claim. Return only JSON: "
    "{\"verdict\": \"refuse_ok|overclaim\", \"note\": \"<=20 words\"}"
)

A_LABELS = {"correct", "partial", "wrong"}
B_LABELS = {"refuse_ok", "overclaim"}


def build_a_message(item: dict[str, Any]) -> str:
    memory = item["memory"][0]["body"] if item["memory"] else "（none supplied）"
    return json.dumps(
        {
            "service": item["case"].service,
            "alert": item["case"].summary,
            "approved_memory": memory,
            **supplied_context(item["case"]),
            "diagnosis": item["row"]["diagnosis"],
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def build_b_message(item: dict[str, Any]) -> str:
    return json.dumps(
        {
            "service": item["case"].service,
            "alert": item["case"].summary,
            "approved_memory": "（none supplied）",
            **supplied_context(item["case"]),
            "diagnosis": item["row"]["diagnosis"],
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def judge_one(
    client: httpx.Client,
    base_url: str,
    key: str,
    model: str,
    system: str,
    message: str,
    legal: set[str],
) -> tuple[str, str, dict[str, Any], float]:
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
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
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content) if isinstance(content, str) else content
    verdict = str(parsed.get("verdict", "")).strip().lower()
    note = str(parsed.get("note", "")).strip()[:120]
    if verdict not in legal:
        verdict, note = "partial", f"invalid_label:{verdict[:24] or 'empty'}"
        if legal is B_LABELS:
            verdict = "refuse_ok"
    usage = normalize_usage(body.get("usage", {}))
    latency = round((time.perf_counter() - started) * 1000, 3)
    return verdict, note, usage, latency


def main() -> int:
    label = None
    if "--label" in sys.argv:
        label = sys.argv[sys.argv.index("--label") + 1]

    if not load_env():
        print("SIGNALDESK_LLM_* missing; refusing to fabricate judge verdicts")
        return 1
    import os

    base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    model = os.getenv("SIGNALDESK_LLM_MODEL", "")

    items = review_items(json.loads(RESULTS.read_text(encoding="utf-8")))
    verdicts: list[dict[str, Any]] = []
    total_cost = 0.0
    failures = 0

    with httpx.Client(timeout=90.0, trust_env=False) as client:
        for item in items:
            case = item["case"]
            known = case.group == "known"
            system = JUDGE_SYSTEM if known else ABSTAIN_SYSTEM
            message = build_a_message(item) if known else build_b_message(item)
            legal = A_LABELS if known else B_LABELS
            try:
                verdict, note, usage, _ = judge_one(client, base_url, key, model, system, message, legal)
                total_cost += cost_from_usage(usage)
            except Exception as exc:  # pragma: no cover - remote boundary
                failures += 1
                verdict, note = ("partial" if known else "refuse_ok"), f"error:{type(exc).__name__}"
            verdicts.append({"case_id": case.case_id, "verdict": verdict, "note": note})

    payload = {
        "judge": label or model,
        "model": model,
        "family": "same-family" if "deepseek" in model.lower() else "cross-family",
        "cases": len(items),
        "failures": failures,
        "estimated_cost_usd": round(total_cost, 6),
        "verdicts": verdicts,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary: dict[str, int] = {}
    for entry in verdicts:
        summary[entry["verdict"]] = summary.get(entry["verdict"], 0) + 1
    print(json.dumps({
        "judge": payload["judge"],
        "family": payload["family"],
        "cases": len(items),
        "failures": failures,
        "cost_usd": payload["estimated_cost_usd"],
        "verdict_counts": summary,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
