"""Build the human-facing G-22/G-23/G-24 review materials.

The generated files are review templates, not experiment outputs.  They never
rewrite the frozen claim results, cross-family verdicts, judge payloads, or gate
ledger.  Re-run this script only when the frozen-input manifest has intentionally
changed.
"""

from __future__ import annotations

import csv
import hashlib
import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.claim_cross_family_labels import local_verdicts
from experiments.rag.claim_holdout_eval import build_fixture
from experiments.rag.claim_label_overrides import OVERRIDES


RAG = ROOT / "experiments" / "rag"
MEMORY = ROOT / "experiments" / "memory"
G22 = RAG / "REVIEW_SHEET_G22.csv"
G23 = RAG / "REVIEW_SHEET_G23.csv"
G24 = MEMORY / "REVIEW_SHEET_G24_SIGNOFF.md"
OUT_MANIFEST = RAG / "CLAIM_HUMAN_REVIEW_SHEETS_MANIFEST.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _source_texts(sources: list[Any]) -> dict[str, str]:
    return {source.source_id: source.text for source in sources}


def build_g22() -> int:
    sources, cases = build_fixture()
    source_map = _source_texts(sources)
    results = _load_json(RAG / "claim_holdout_results.json")["rows"]
    rows = results["hardened"]
    by_id = {row["case_id"]: row for row in rows}
    with G22.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=(
                "case_id",
                "category",
                "domain",
                "claim",
                "cited_source_ids",
                "cited_source_text",
                "human_status",
                "note",
            ),
        )
        writer.writeheader()
        for case in cases:
            row = by_id[case.case_id]
            cited = list(case.claim.citations)
            writer.writerow(
                {
                    "case_id": case.case_id,
                    "category": case.category,
                    "domain": case.domain,
                    "claim": case.claim.text,
                    "cited_source_ids": " | ".join(cited),
                    "cited_source_text": "\n---\n".join(source_map[item] for item in cited),
                    "human_status": "",
                    "note": "",
                }
            )
    return len(cases)


def build_g23() -> tuple[int, list[str], dict[str, Any]]:
    sources, cases = build_fixture()
    source_map = _source_texts(sources)
    cross_payload = _load_json(RAG / "claim_cross_family_verdicts.json")
    cross = {row["case_id"]: row for row in cross_payload["verdicts"]}
    local = local_verdicts()
    llm_rows = _load_json(RAG / "claim_llm_holdout_results.json")["rows"]
    llm = {row["case_id"]: row for row in llm_rows if row.get("arm") == "llm"}
    expected = {case.case_id: case for case in cases}
    contested: list[str] = []
    for case_id, row in cross.items():
        local_status = local.get(case_id, {}).get("status")
        if (
            local_status is not None
            and row.get("status") == local_status
            and row.get("status") != expected[case_id].expected
        ):
            contested.append(case_id)
    contested.sort()

    with G23.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=(
                "case_id",
                "category",
                "domain",
                "claim",
                "cited_source_ids",
                "cited_source_text",
                "cross_family_status",
                "cross_family_reason",
                "same_family_status",
                "same_family_latency_ms",
                "same_family_cost_usd",
                "requires_owner_review",
                "recorded_owner_status",
                "owner_status",
                "owner_note",
                "reviewer_confirmation",
                "cross_family_latency_ms",
                "cross_family_cost_usd",
                "cross_family_telemetry_note",
            ),
        )
        writer.writeheader()
        for case_id in sorted(cross):
            case = expected[case_id]
            cited = list(case.claim.citations)
            same = llm.get(case_id, {})
            cross_row = cross[case_id]
            writer.writerow(
                {
                    "case_id": case_id,
                    "category": case.category,
                    "domain": case.domain,
                    "claim": case.claim.text,
                    "cited_source_ids": " | ".join(cited),
                    "cited_source_text": "\n---\n".join(source_map[item] for item in cited),
                    "cross_family_status": cross_row.get("status", ""),
                    "cross_family_reason": cross_row.get("reason", ""),
                    "same_family_status": same.get("predicted", ""),
                    "same_family_latency_ms": same.get("latency_ms", ""),
                    "same_family_cost_usd": same.get("cost_usd", ""),
                    "requires_owner_review": "yes" if case_id in contested else "no",
                    "recorded_owner_status": OVERRIDES.get(case_id, ("", "", ""))[0],
                    "owner_status": OVERRIDES.get(case_id, ("", "", ""))[0],
                    "owner_note": OVERRIDES.get(case_id, ("", "", ""))[1],
                    "reviewer_confirmation": "",
                    "cross_family_latency_ms": "",
                    "cross_family_cost_usd": "",
                    "cross_family_telemetry_note": "MISSING: pasted verdict has no timestamp or provider billing",
                }
            )

    same_rows = [row for row in llm.values()]
    p50 = statistics.median(row["latency_ms"] for row in same_rows)
    total_cost = sum(row.get("cost_usd", 0.0) for row in same_rows)
    partials = sum(row.get("predicted") == "partial" for row in same_rows)
    xs03 = next(row for row in same_rows if row.get("case_id") == "xs-03")
    metrics = {
        "same_family_cases": len(same_rows),
        "same_family_p50_ms": round(p50, 3),
        "same_family_cost_usd": round(total_cost, 6),
        "same_family_partial_count": partials,
        "same_family_partial_rate": round(partials / len(same_rows), 4),
        "xs_03_known_failure": {
            "predicted": xs03.get("predicted"),
            "reason": xs03.get("reason"),
            "latency_ms": xs03.get("latency_ms"),
            "cost_usd": xs03.get("cost_usd"),
        },
    }
    return len(cross), contested, metrics


def build_g24() -> None:
    G24.write_text(
        """# G-24 · 外部 judge 辅助复核签字单

这不是新的 31-case 评分表。G-24 的三个结构条件已经满足；它仍 blocked 是项目立场：
外部 judge 可以辅助缩小人工范围，但不得把 judge 结果升格为人工复核。

## 已核对条件

- [x] 冲突案例单独列出：`experiments/memory/REVIEW_FOCUS_G13.md` / `JUDGE_AGREEMENT_G13.md`。
- [x] `experiments/memory/human_review.json` 没有 `judge` 字段；人工记录与 judge 记录分离。
- [x] judge payload 同时包含 `supplied_observations` 与 `supplied_runbooks`；v3 结果作为辅助证据留档。

## 项目所有者确认

- judge 是否可以直接写入 `human_review.json`：**否**。
- `k-warehouse-sync` 最终人工结论：**partial**。
- G-24 处理方式：**继续保持 blocked（立场性决定，不因结构条件满足而自动放行）**。

## 留档签名

- reviewer: ____________________
- reviewed_at: ____________________
- note: ________________________________________________________________

完成本页不改变 G-24 或 G-13 的门禁状态，也不应把 judge 字段写入人工记录。
""",
        encoding="utf-8",
    )


def main() -> int:
    g22_count = build_g22()
    g23_count, contested, metrics = build_g23()
    build_g24()
    payload = {
        "manifest_version": "claim-human-review-sheets.v1",
        "generated_at": "2026-11-13",
        "purpose": "fillable templates only; no gate state is changed",
        "g22": {"path": str(G22.relative_to(ROOT)), "rows": g22_count},
        "g23": {
            "path": str(G23.relative_to(ROOT)),
            "rows": g23_count,
            "contested_rows_requiring_owner_review": contested,
            "same_family_metrics": metrics,
        },
        "g24": {"path": str(G24.relative_to(ROOT)), "structural_signoff_only": True},
        "outputs": {},
    }
    for path in (G22, G23, G24):
        payload["outputs"][str(path.relative_to(ROOT))] = {
            "sha256": _sha256(path),
            "bytes": path.stat().st_size,
        }
    OUT_MANIFEST.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote G-22={g22_count} rows; G-23={g23_count} rows; contested={len(contested)}; G-24 signoff")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
