"""Larger held-out DeepSeek evaluation with a deterministic citation gate.

The experiment uses 20 synthetic variants derived from the existing hidden
incident shapes. It makes 60 provider calls total: one full-evidence call and
two specialist calls per case. The parallel specialist output is scored twice:
once as raw model citations and once after the deterministic typed/version gate.
The gate adds no provider calls, so the comparison stays within a fixed budget.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.citation_gate import sources_from_evidence, validate_citations  # noqa: E402
from app.model_provider import DeterministicMockProvider, OpenAICompatibleProvider, SynthesisResult  # noqa: E402
from experiments.model_ablation.hidden_ablation import HiddenCase, build_hidden_cases  # noqa: E402


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() and key.strip() not in os.environ:
            os.environ[key.strip()] = value.strip().strip('"').strip("'")


def expanded_cases(limit: int = 20) -> list[HiddenCase]:
    base = build_hidden_cases()
    cases: list[HiddenCase] = []
    for index in range(limit):
        original = base[index % len(base)]
        suffix = f"-{index + 1:02d}"
        id_map = {book["id"]: f"{book['id']}{suffix}" for book in original.runbooks}
        runbooks = tuple({**book, "id": id_map[book["id"]], "status": "superseded" if "old" in book["id"] else "active", "source_type": "runbook"} for book in original.runbooks)
        observations = tuple({**item, "detail": f"{item.get('detail', '')}; heldout_variant={index + 1}"} for item in original.observations)
        cases.append(
            replace(
                original,
                case_id=f"{original.case_id}{suffix}",
                summary=f"{original.summary} (held-out variant {index + 1})",
                required_citations=tuple(id_map[item] for item in original.required_citations),
                observations=observations,
                runbooks=runbooks,
            )
        )
    return cases


class Runner:
    def __init__(self) -> None:
        base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
        api_key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
        model = os.getenv("SIGNALDESK_LLM_MODEL", "")
        self.remote = bool(base_url and api_key and model)
        self.client = httpx.Client(timeout=90.0, trust_env=False) if self.remote else None
        self.provider = OpenAICompatibleProvider(base_url, api_key, model, timeout_seconds=90.0, client=self.client) if self.remote else DeterministicMockProvider()
        self.name = getattr(self.provider, "name", "unknown")
        self.requests = 0
        self.failures: list[str] = []

    def close(self) -> None:
        if self.client:
            self.client.close()

    def call(self, case: HiddenCase, observations: list[dict[str, str]], label: str) -> tuple[SynthesisResult | None, float]:
        self.requests += 1
        started = time.perf_counter()
        try:
            result = self.provider.synthesize(
                {"title": case.summary, "service": case.service, "severity": "SEV2", "summary": case.summary, "payload": {"evaluation_label": label}},
                observations,
                list(case.runbooks),
            )
            return result, round((time.perf_counter() - started) * 1000, 3)
        except Exception as exc:  # do not persist provider response or credentials
            self.failures.append(f"{case.case_id}:{label}:{type(exc).__name__}")
            return None, round((time.perf_counter() - started) * 1000, 3)


def _catalog(case: HiddenCase) -> dict[str, Any]:
    return {item.source_id: item for item in sources_from_evidence(case.observations, case.runbooks)}


def evaluate(case: HiddenCase, result: SynthesisResult | None, mode: str, latency_ms: float, gate: bool = False) -> dict[str, Any]:
    if result is None:
        return {"mode": mode, "case_id": case.case_id, "failed": True, "coverage": 0.0, "root_cause_hit": 0.0, "unsupported_claim_rate": 1.0, "stale_citation_rate": 1.0, "unknown_citation_rate": 1.0, "gate_rejected_rate": 1.0, "latency_ms": latency_ms, "citations": [], "accepted_citations": [], "usage": {}}
    raw = [str(item) for item in result.citations]
    catalog = _catalog(case)
    gate_report = validate_citations(raw, catalog.values())
    citations = list(gate_report["accepted"] if gate else raw)
    required = set(case.required_citations)
    stale = sum(1 for item in raw if item in catalog and catalog[item].status == "superseded")
    unknown = sum(1 for item in raw if item not in catalog)
    coverage = len(required & set(citations)) / max(1, len(required))
    unsupported = sum(item not in required for item in citations) / max(1, len(citations))
    diagnosis = result.diagnosis.lower()
    root_hit = float(any(term in diagnosis for term in case.root_terms))
    return {
        "mode": mode,
        "case_id": case.case_id,
        "failed": False,
        "coverage": round(coverage, 4),
        "root_cause_hit": root_hit,
        "unsupported_claim_rate": round(unsupported, 4),
        "stale_citation_rate": round(stale / max(1, len(raw)), 4),
        "unknown_citation_rate": round(unknown / max(1, len(raw)), 4),
        "gate_rejected_rate": round(len(gate_report["rejected"]) / max(1, len(raw)), 4),
        "latency_ms": latency_ms,
        "citations": raw,
        "accepted_citations": citations,
        "gate_rejected": gate_report["rejected"],
        "usage": getattr(result, "usage", {}),
    }


def merge_results(results: list[SynthesisResult]) -> SynthesisResult | None:
    if not results:
        return None
    return SynthesisResult(
        diagnosis=" ".join(item.diagnosis for item in results),
        confidence=min(item.confidence for item in results),
        citations=[citation for item in results for citation in item.citations],
    )


def cost_from_usage(rows: list[dict[str, Any]]) -> dict[str, float]:
    prompt = completion = hit = miss = 0
    for row in rows:
        usage = row.get("usage", {})
        prompt += int(usage.get("prompt_tokens", 0))
        completion += int(usage.get("completion_tokens", 0))
        hit += int(usage.get("cache_hit_tokens", usage.get("cached_tokens", 0)))
        miss += int(usage.get("cache_miss_tokens", max(0, int(usage.get("prompt_tokens", 0)) - int(usage.get("cached_tokens", 0)))))
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cache_hit_tokens": hit,
        "cache_miss_tokens": miss,
        "total_tokens": prompt + completion,
        "offpeak_usd": round((hit * 0.003 + miss * 0.15 + completion * 0.60) / 1_000_000, 8),
        "peak_usd": round((hit * 0.006 + miss * 0.30 + completion * 1.20) / 1_000_000, 8),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for mode in ("single", "parallel_raw", "parallel_typed_gate"):
        current = [row for row in rows if row["mode"] == mode]
        result[mode] = {
            "cases": len(current),
            "coverage": round(statistics.mean(row["coverage"] for row in current), 4),
            "root_cause_hit": round(statistics.mean(row["root_cause_hit"] for row in current), 4),
            "unsupported_claim_rate": round(statistics.mean(row["unsupported_claim_rate"] for row in current), 4),
            "stale_citation_rate": round(statistics.mean(row["stale_citation_rate"] for row in current), 4),
            "unknown_citation_rate": round(statistics.mean(row["unknown_citation_rate"] for row in current), 4),
            "gate_rejected_rate": round(statistics.mean(row["gate_rejected_rate"] for row in current), 4),
            "p50_latency_ms": round(statistics.median(row["latency_ms"] for row in current), 3),
            "p95_latency_ms": round(sorted(row["latency_ms"] for row in current)[min(len(current) - 1, int(len(current) * 0.95))], 3),
            "failed_cases": sum(1 for row in current if row["failed"]),
        }
    return result


def run(limit: int = 20) -> dict[str, Any]:
    load_env()
    cases = expanded_cases(limit)
    runner = Runner()
    rows: list[dict[str, Any]] = []
    usage_rows: list[dict[str, Any]] = []
    try:
        for case in cases:
            single, single_ms = runner.call(case, list(case.observations), "single")
            single_row = evaluate(case, single, "single", single_ms)
            rows.append(single_row)
            if single:
                usage_rows.append(single_row)

            parts: list[SynthesisResult] = []
            part_latency = 0.0
            midpoint = len(case.observations) // 2
            for index, evidence in enumerate((case.observations[:midpoint], case.observations[midpoint:]), start=1):
                part, part_ms = runner.call(case, list(evidence), f"parallel-specialist-{index}")
                part_latency += part_ms
                if part:
                    parts.append(part)
                    usage_rows.append({"usage": getattr(part, "usage", {})})
            merged = merge_results(parts)
            rows.append(evaluate(case, merged, "parallel_raw", part_latency))
            rows.append(evaluate(case, merged, "parallel_typed_gate", part_latency, gate=True))
    finally:
        runner.close()
    return {
        "provider": runner.name,
        "remote_configured": runner.remote,
        "cases": len(cases),
        "requests": runner.requests,
        "failures": runner.failures,
        "summary": summarize(rows),
        "usage_totals": cost_from_usage(usage_rows),
        "rows": rows,
        "contract": "single + two specialists per case; typed-gate is a deterministic re-score of the same specialist responses",
    }


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("larger_hidden_results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "rows"}, ensure_ascii=False, indent=2))
