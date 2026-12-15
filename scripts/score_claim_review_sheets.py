"""Validate filled claim review sheets without changing experiment artifacts."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.claim_holdout_eval import build_fixture


VALID = {"supported", "partial", "unsupported"}


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _load_results() -> tuple[dict[str, str], dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    _, cases = build_fixture()
    expected = {case.case_id: case.expected for case in cases}
    holdout = json.loads((ROOT / "experiments/rag/claim_holdout_results.json").read_text(encoding="utf-8"))["rows"]
    hardened = {row["case_id"]: row for row in holdout["hardened"]}
    llm_payload = json.loads((ROOT / "experiments/rag/claim_llm_holdout_results.json").read_text(encoding="utf-8"))
    llm = {row["case_id"]: row for row in llm_payload["rows"] if row.get("arm") == "llm"}
    return expected, hardened, llm


def score_g22(path: Path) -> dict[str, Any]:
    rows = _read(path)
    expected, hardened, llm = _load_results()
    problems: list[str] = []
    if len(rows) != 200:
        problems.append(f"expected 200 rows, got {len(rows)}")
    ids = [row.get("case_id", "") for row in rows]
    if len(set(ids)) != len(ids):
        problems.append("duplicate case_id")
    if set(ids) != set(expected):
        problems.append("case_id set does not match the frozen 200-case holdout")
    for row in rows:
        status = row.get("human_status", "").strip().lower()
        if status not in VALID:
            problems.append(f"{row.get('case_id')}: human_status must be supported|partial|unsupported")
    if problems:
        return {"ok": False, "problems": problems}

    human = {row["case_id"]: row["human_status"].strip().lower() for row in rows}

    def agreement(predictions: dict[str, dict[str, str]]) -> dict[str, Any]:
        usable = [case_id for case_id in human if case_id in predictions]
        return {
            "cases": len(usable),
            "status_accuracy": round(
                sum(predictions[case_id]["predicted"] == human[case_id] for case_id in usable) / len(usable), 4
            ),
            "unsupported_false_accept": round(
                sum(human[case_id] != "supported" and predictions[case_id]["predicted"] == "supported" for case_id in usable)
                / max(1, sum(human[case_id] != "supported" for case_id in usable)),
                4,
            ),
        }

    return {
        "ok": True,
        "human_counts": {status: sum(value == status for value in human.values()) for status in sorted(VALID)},
        "against_hardened": agreement(hardened),
        "against_llm": agreement(llm),
        "note": "human labels are the reviewer's adjudication; this script does not promote them to G-22 automatically",
    }


def score_g23(path: Path) -> dict[str, Any]:
    rows = _read(path)
    expected, _, _ = _load_results()
    problems: list[str] = []
    if len(rows) != 100:
        problems.append(f"expected 100 rows, got {len(rows)}")
    ids = [row.get("case_id", "") for row in rows]
    if len(set(ids)) != len(ids):
        problems.append("duplicate case_id")
    if any(row.get("cross_family_latency_ms", "").strip() or row.get("cross_family_cost_usd", "").strip() for row in rows):
        problems.append("cross-family latency/cost must remain blank: the pasted verdict has no telemetry")
    required = [row["case_id"] for row in rows if row.get("requires_owner_review") == "yes"]
    for row in rows:
        if row.get("requires_owner_review") == "yes" and row.get("owner_status", "").strip().lower() not in VALID:
            problems.append(f"{row.get('case_id')}: owner_status is required for contested rows")
    if problems:
        return {"ok": False, "problems": problems}
    return {
        "ok": True,
        "rows": len(rows),
        "contested_rows_reviewed": len(required),
        "cross_family_latency_cost": "missing; engineering rerun required",
        "gate_effect": "G-23 remains blocked until cross-family provider telemetry is captured",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--g22", type=Path)
    parser.add_argument("--g23", type=Path)
    args = parser.parse_args()
    if not args.g22 and not args.g23:
        parser.error("provide --g22 and/or --g23")
    result: dict[str, Any] = {}
    if args.g22:
        result["g22"] = score_g22(args.g22)
    if args.g23:
        result["g23"] = score_g23(args.g23)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if all(item.get("ok") for item in result.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
