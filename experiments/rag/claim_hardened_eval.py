"""Hardened claim-grounding evaluation on the shared adversarial fixture.

Three arms are compared on exactly the same claims and labels:

- ``lexical``: ``app.claim_grounding.ground_claims`` (frozen baseline),
- ``rules``: ``experiments.rag.claim_rules_eval.evaluate_claim`` (earlier spike),
- ``hardened``: ``app.claim_grounding.ground_claims_hardened`` (this change).

The fixture is imported from ``claim_adversarial_eval.build_fixture`` instead of
being copied, so the historical numbers stay reproducible and the three arms
cannot drift onto different data. Labels are generated from the fixture
contract; ``review_like`` is a deterministic audit slice, not human annotation.
No model call and no network access are used.

Run directly::

    python experiments/rag/claim_hardened_eval.py
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims, ground_claims_hardened
from experiments.rag.claim_adversarial_eval import build_fixture, evaluate as evaluate_baseline
from experiments.rag.claim_generalization_eval import build_fixture as build_generalization_fixture
from experiments.rag.claim_rules_eval import evaluate_claim

Predictor = Callable[[GroundingClaim, list[GroundingSource]], tuple[str, list[str], str]]


def _predict_lexical(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, list[str], str]:
    report = ground_claims([claim], cited)
    return report["claims"][0]["status"], report["accepted_citations"], ""


def _predict_rules(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, list[str], str]:
    report = evaluate_claim(claim, cited)
    return report["status"], report.get("accepted", []), ""


def _predict_hardened(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, list[str], str]:
    report = ground_claims_hardened([claim], cited)
    return report["claims"][0]["status"], report["accepted_citations"], report["claims"][0]["reason"]


PREDICTORS: dict[str, Predictor] = {
    "lexical": _predict_lexical,
    "rules": _predict_rules,
    "hardened": _predict_hardened,
}


def measure(sources: list[GroundingSource], cases: list[Any], arm: str) -> list[dict[str, Any]]:
    """Run one arm and record status, reason code and per-call latency."""

    catalog = {source.source_id: source for source in sources}
    predictor = PREDICTORS[arm]
    rows: list[dict[str, Any]] = []
    for case in cases:
        cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]
        started = time.perf_counter()
        predicted, accepted, reason = predictor(case.claim, cited)
        rows.append({
            "claim_id": case.claim.claim_id,
            "category": case.category,
            "expected": case.expected,
            "predicted": predicted,
            "accepted": accepted,
            "reason": reason,
            "review_like": case.review_like,
            "latency_ms": round((time.perf_counter() - started) * 1000, 6),
        })
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Same metric definitions as ``claim_adversarial_eval.evaluate_arm``."""

    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        by_category[category] = {
            "cases": len(subset),
            "status_accuracy": round(sum(row["expected"] == row["predicted"] for row in subset) / len(subset), 4),
            "false_accept_rate": round(sum(
                row["expected"] != "supported" and row["predicted"] == "supported" for row in subset
            ) / len(subset), 4),
            "false_reject_rate": round(sum(
                row["expected"] == "supported" and row["predicted"] != "supported" for row in subset
            ) / len(subset), 4),
        }
    positives = [row for row in rows if row["expected"] == "supported"]
    predicted_positive = [row for row in rows if row["predicted"] == "supported"]
    latencies = sorted(row["latency_ms"] for row in rows)
    review_rows = [row for row in rows if row["review_like"]]
    metrics = {
        "cases": len(rows),
        "status_accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4),
        "supported_precision": round(sum(
            row["expected"] == "supported" for row in predicted_positive
        ) / max(1, len(predicted_positive)), 4),
        "supported_recall": round(sum(
            row["predicted"] == "supported" for row in positives
        ) / max(1, len(positives)), 4),
        "unsupported_false_accept_rate": round(sum(
            row["expected"] != "supported" and row["predicted"] == "supported" for row in rows
        ) / max(1, sum(row["expected"] != "supported" for row in rows)), 4),
        "review_like_cases": len(review_rows),
        "review_like_accuracy": round(sum(
            row["expected"] == row["predicted"] for row in review_rows
        ) / max(1, len(review_rows)), 4),
        "p50_latency_ms": round(statistics.median(latencies), 6),
        "p95_latency_ms": round(latencies[int(len(latencies) * 0.95) - 1], 6),
    }
    return {"metrics": metrics, "by_category": by_category}


def _reason_summary(rows: list[dict[str, Any]]) -> str:
    counts = Counter(row["reason"] for row in rows if row["reason"])
    if not counts:
        return "-"
    return ", ".join(f"`{code}` ({count})" for code, count in counts.most_common())


def _fmt(value: float) -> str:
    return f"`{value:.4f}`"


def build_markdown(result: dict[str, Any]) -> str:
    arms = ("lexical", "rules", "hardened")
    categories = result["categories"]
    metrics = {arm: result[arm]["metrics"] for arm in arms}
    by_category = {arm: result[arm]["by_category"] for arm in arms}
    rows = result["rows"]

    lines: list[str] = [
        "# Hardened claim grounding evaluation",
        "",
        "This gate compares three offline arms on the *same* adversarial fixture: "
        "`experiments/rag/claim_adversarial_eval.build_fixture` is imported, not "
        "copied, so the claims, sources and contract-generated labels are identical "
        "to the historical run.",
        "",
        f"- Fixture: {result['fixture']}",
        f"- Claims: {result['claims']}, sources: {result['sources']}, categories: {len(categories)}",
        "- Labels: generated from the fixture contract. `review_like` is a "
        "deterministic audit slice, not human annotation.",
        "- Cost: pure Python rules. No model call, no network access, no randomness.",
        "",
        "## Arms",
        "",
        "| Arm | Implementation |",
        "|---|---|",
        "| lexical | `app.claim_grounding.ground_claims` (frozen baseline) |",
        "| rules | `experiments/rag/claim_rules_eval.evaluate_claim` (earlier spike) |",
        "| hardened | `app.claim_grounding.ground_claims_hardened` (this change) |",
        "",
        "## Headline results",
        "",
        "| Arm | Status accuracy | Supported precision | Supported recall | "
        "Unsupported false-accept | Review-like accuracy | p50 ms | p95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in arms:
        current = metrics[arm]
        lines.append(
            f"| {arm} | {_fmt(current['status_accuracy'])} | {_fmt(current['supported_precision'])} | "
            f"{_fmt(current['supported_recall'])} | {_fmt(current['unsupported_false_accept_rate'])} | "
            f"{_fmt(current['review_like_accuracy'])} | `{current['p50_latency_ms']:.4f}` | "
            f"`{current['p95_latency_ms']:.4f}` |"
        )

    rules_p50 = max(metrics["rules"]["p50_latency_ms"], 1e-9)
    lines += [
        "",
        f"Latency note: the hardened arm costs {metrics['hardened']['p50_latency_ms'] / rules_p50:.2f}x "
        "the earlier rules spike at p50 and stays well below 1 ms per claim; the extra "
        "cost comes from quantity/context parsing and per-source analysis.",
        "",
        "**Read this table carefully.** A perfect score on a synthetic fixture that "
        "the rules were designed against is a statement about fixture coverage, not "
        "about model capability. The honest interpretation is in *What is still "
        "broken or out of scope* and in the boundary statement below.",
        "",
        "## Per-category status accuracy",
        "",
        "| Category | Cases | Lexical | Rules | Hardened | Hardened primary reasons |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for category in categories:
        counts = by_category["hardened"][category]["cases"]
        hardened_rows = [row for row in rows["hardened"] if row["category"] == category]
        lines.append(
            f"| {category} | {counts} | "
            f"{_fmt(by_category['lexical'][category]['status_accuracy'])} | "
            f"{_fmt(by_category['rules'][category]['status_accuracy'])} | "
            f"{_fmt(by_category['hardened'][category]['status_accuracy'])} | "
            f"{_reason_summary(hardened_rows)} |"
        )

    improved: list[str] = []
    regressed: list[str] = []
    still_broken: list[str] = []
    for category in categories:
        before = by_category["rules"][category]["status_accuracy"]
        after = by_category["hardened"][category]["status_accuracy"]
        if after > before:
            improved.append(f"- `{category}`: rules {_fmt(before)} -> hardened {_fmt(after)}")
        elif after < before:
            regressed.append(f"- `{category}`: rules {_fmt(before)} -> hardened {_fmt(after)}")
        if after < 1.0:
            still_broken.append(f"- `{category}`: hardened {_fmt(after)}")

    lines += ["", "## What this run improved", ""]
    lines += improved or ["- Nothing improved relative to the rules arm."]
    lines += ["", "## Regressions relative to the rules arm", ""]
    lines += regressed or ["- None on this fixture."]

    lines += ["", "## What is still broken or out of scope", ""]
    if still_broken:
        lines += [
            "These categories are still not clean on the hardened arm and are reported "
            "as-is rather than hidden:",
            "",
        ]
        lines += still_broken
        lines += [""]
    else:
        lines += [
            "Every category in *this* fixture is now at 1.0. That is not evidence of "
            "general entailment; it is evidence that the rules cover the documented "
            "failure modes of this fixture. The known limits below are deliberate:",
            "",
        ]
    lines += [
        "- **Paraphrase and synonyms are not solved.** Matching is still lexical plus "
        "structural. A small synonym table exists, but open paraphrases are rejected. "
        "The secondary slice below shows this directly.",
        "- **Negation is parity-based per clause.** `not`, `no`, `never`, `without`, "
        "`absent` are counted and compared by parity. Quantifier negation "
        "(`not every`, `no service except`), scope of negation inside relative clauses, "
        "and sarcasm/hedging are not modeled.",
        "- **Scope covers only two markers.** Universal (`all/every/any`) versus "
        "restrictive (`only/just/solely`) plus `service-NN` identity. Exception lists, "
        "set semantics, and implicit widening are not modeled.",
        "- **Units come from a fixed table** (`ms/s/min/h/KB/MB/GB/TB/%`). Currency, "
        "temperature, rates (`per second`), compound units and unknown units are treated "
        "as unverifiable and therefore rejected: a conservative choice that trades "
        "recall for precision.",
        "- **Ranges are explicitly worded only** (`at most`, `above`, `between X and Y`, "
        "`<`, `>=`). `about/roughly`, open-ended thresholds, and `5-10%` attached to "
        "different metrics are not resolved beyond the anchor-context heuristic.",
        "- **Time windows are limited.** In-text evidence windows are same-day clock "
        "times (`HH:MM`, or `between 10:00 and 10:10`); ISO-date claims are compared "
        "against `valid_from`/`valid_to` source metadata when present. Dates without a "
        "metadata window, time zones, durations crossing midnight (`23:50-00:10`), and "
        "relative words (`yesterday`) are not handled. A claim that mentions a time but "
        "whose evidence has no clock or window is rejected as `time_window_unverifiable`.",
        "- **Cross-source composition is additive term coverage.** It requires two "
        "contributing sources and 0.8 combined term coverage, and it verifies numerics "
        "and time across the union. It does *not* verify causal or ordering relations "
        "such as `after`/`because`.",
        "- **Chinese support is a small replacement table**, not segmentation. "
        "Chinese-dominant text, synonym-heavy Chinese, and numerals above 千 will fail.",
        "",
        "## Secondary sanity slice (different fixture, not the gate metric)",
        "",
        "The hardened arm is also run on the 200-claim controlled generalization "
        "fixture (`claim_generalization_eval.build_fixture`) purely as an anti-overfit "
        "signal. It is a different fixture with a different label contract, and it is "
        "not the G-12 metric.",
        "",
        "| Category | Hardened status accuracy |",
        "|---|---:|",
    ]
    for category, summary in result["secondary"]["by_category"].items():
        lines.append(f"| {category} | {_fmt(summary['status_accuracy'])} |")
    secondary = result["secondary"]["metrics"]
    lines += [
        "",
        f"Overall: status accuracy {_fmt(secondary['status_accuracy'])}, supported "
        f"precision/recall {_fmt(secondary['supported_precision'])}/"
        f"{_fmt(secondary['supported_recall'])}. The paraphrase category stays at 0.0: "
        "this gate has no general paraphrase lexicon, and it is reported instead of "
        "being patched with fixture-specific synonyms.",
        "",
        "## Boundary statement",
        "",
        "This is a **synthetic, English-dominant, machine-labeled** evaluation. It has "
        "no human annotation, no production traffic, no multilingual corpus and no "
        "independent human-checked entailment set. A high score here must not be used "
        "as a production release criterion, must not be cited as evidence of general "
        "natural-language entailment, and must not be used to relax rejection rules. "
        "It only shows that explicit rules can cover the failure modes this fixture "
        "was built to expose. Promotion of claim-to-span rejection still requires an "
        "independent, human-checked adversarial set and a reviewed gate decision.",
        "",
        "## Reproduction",
        "",
        "```powershell",
        "python experiments/rag/claim_hardened_eval.py",
        "python experiments/rag/claim_adversarial_eval.py",
        "python -m pytest -q tests/test_claim_hardened.py",
        "```",
        "",
        "Raw per-claim rows are written to `claim_hardened_results.json`.",
        "",
    ]
    return "\n".join(lines)


def evaluate() -> dict[str, Any]:
    sources, cases = build_fixture()
    arms = {arm: measure(sources, cases, arm) for arm in PREDICTORS}
    summaries = {arm: summarize(rows) for arm, rows in arms.items()}

    # Reproducibility guard: the baseline arms must match the historical script.
    historical = evaluate_baseline()
    guard: dict[str, str] = {}
    for arm in ("lexical", "rules"):
        current = summaries[arm]["metrics"]
        previous = historical[arm]["metrics"]
        same = all(
            current[key] == previous[key]
            for key in ("status_accuracy", "supported_precision", "supported_recall")
        )
        guard[arm] = "match" if same else "MISMATCH"

    gen_sources, gen_cases = build_generalization_fixture()
    secondary_rows = measure(gen_sources, gen_cases, "hardened")

    return {
        "fixture": "20 synthetic services / 240 claims / 80 sources",
        "claims": len(cases),
        "sources": len(sources),
        "labeling": "contract-generated labels; review_like is a deterministic audit slice, not human annotation",
        "categories": sorted({case.category for case in cases}),
        "reproducibility_guard": guard,
        **{arm: summaries[arm] for arm in PREDICTORS},
        "rows": arms,
        "secondary": {
            "fixture": "5 source records x 20 services / 200 claims (generalization fixture)",
            "metrics": summarize(secondary_rows)["metrics"],
            "by_category": summarize(secondary_rows)["by_category"],
            "rows": secondary_rows,
        },
    }


if __name__ == "__main__":
    result = evaluate()
    destination = Path(__file__).with_name("claim_hardened_results.json")
    destination.write_text(json.dumps(result, indent=2), encoding="utf-8")
    markdown = build_markdown(result)
    Path(__file__).with_name("CLAIM_HARDENED_RESULTS.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(json.dumps({"reproducibility_guard": result["reproducibility_guard"]}, indent=2))
