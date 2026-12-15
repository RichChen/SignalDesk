from __future__ import annotations

import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAG = ROOT / "experiments" / "rag"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_g22_sheet_is_blind_and_complete():
    rows = _rows(RAG / "REVIEW_SHEET_G22.csv")
    assert len(rows) == 200
    assert len({row["case_id"] for row in rows}) == 200
    assert "expected" not in rows[0]
    assert "predicted" not in rows[0]
    assert all(row["human_status"] == "" for row in rows)


def test_g23_sheet_separates_cross_family_telemetry_and_disputes():
    rows = _rows(RAG / "REVIEW_SHEET_G23.csv")
    assert len(rows) == 100
    contested = [row for row in rows if row["requires_owner_review"] == "yes"]
    assert len(contested) == 8
    assert all(row["cross_family_latency_ms"] == "" for row in rows)
    assert all(row["cross_family_cost_usd"] == "" for row in rows)
    assert all(row["cross_family_telemetry_note"].startswith("MISSING:") for row in rows)


def test_g24_is_structural_signoff_only():
    text = (ROOT / "experiments" / "memory" / "REVIEW_SHEET_G24_SIGNOFF.md").read_text(encoding="utf-8")
    assert "supplied_observations" in text
    assert "supplied_runbooks" in text
    assert "k-warehouse-sync` 最终人工结论：**partial**" in text
    assert "judge 是否可以直接写入 `human_review.json`：**否**" in text


def test_human_sheet_manifest_matches_outputs():
    payload = json.loads((RAG / "CLAIM_HUMAN_REVIEW_SHEETS_MANIFEST.json").read_text(encoding="utf-8"))
    assert payload["g22"]["rows"] == 200
    assert payload["g23"]["rows"] == 100
    assert len(payload["g23"]["contested_rows_requiring_owner_review"]) == 8
    assert payload["g23"]["same_family_metrics"]["same_family_p50_ms"] == 1167.151
    assert payload["g23"]["same_family_metrics"]["xs_03_known_failure"]["reason"] == "error:JSONDecodeError"
