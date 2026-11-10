"""Offline tests for the G-13 review-sheet exporter.

The exporter only reads the saved run, so these tests are hermetic and free.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import (
    REVIEW_ARM,
    export,
    render_key,
    render_sheet,
    review_items,
)

RESULTS = ROOT / "experiments" / "memory" / "calibrated_memory_results.json"


def _payload() -> dict:
    return json.loads(RESULTS.read_text(encoding="utf-8"))


def test_review_items_are_held_out_rows_for_the_reviewed_arm(tmp_path: Path):
    items = review_items(_payload())

    assert items
    assert all(item["row"]["arm"] == REVIEW_ARM for item in items)
    assert all(item["row"]["split"] == "test" for item in items)
    known = [item for item in items if item["case"].group == "known"]
    assert len(known) == 20
    # G-13 asks for 20 reviewed diagnoses, so the required half must be exactly 20.
    assert items[0]["case"].group == "known"


def test_every_item_carries_the_inputs_the_model_saw():
    for item in review_items(_payload()):
        case = item["case"]
        assert case.observations
        assert case.service and case.summary
        assert "diagnosis" in item["row"]
        # Known cases must have exactly one selected memory; others must have none.
        if case.group == "known":
            assert len(item["memory"]) == 1
            assert item["memory"][0]["status"] == "active"
        else:
            assert item["memory"] == []
            assert item["gate"]["decision"] != "selected"


def test_sheet_is_blind_and_key_is_not():
    items = review_items(_payload())
    sheet = render_sheet(items)
    key = render_key(items)

    # The sheet must not leak the grading standard.
    assert "期望根因关键词" not in sheet
    assert "root_terms" not in sheet
    # The key must contain it.
    assert "期望根因关键词" in key
    # Both must reference each other so the ordering is obvious.
    assert "REVIEW_ANSWER_KEY_G13.md" in sheet
    assert "REVIEW_SHEET_G13.md" in key


def test_sheet_has_checkboxes_and_the_pass_bar():
    sheet = render_sheet(review_items(_payload()))

    assert sheet.count("[ ] 正确") == 20
    assert sheet.count("[ ] 应当拒答") == 11
    assert "平均分 ≥ 0.9" in sheet
    assert "先填完再打开" in sheet


def test_sheet_sections_are_numbered_and_complete():
    items = review_items(_payload())
    sheet = render_sheet(items)
    known = sum(1 for item in items if item["case"].group == "known")

    for index in range(1, known + 1):
        assert f"### A{index:02d} · " in sheet
    for index in range(1, len(items) - known + 1):
        assert f"### B{index:02d} · " in sheet


def test_export_writes_both_files_deterministically(tmp_path: Path):
    sheet, key = tmp_path / "sheet.md", tmp_path / "key.md"

    export(RESULTS, sheet, key)
    first_sheet = sheet.read_text(encoding="utf-8")
    first_key = key.read_text(encoding="utf-8")

    export(RESULTS, sheet, key)

    assert sheet.read_text(encoding="utf-8") == first_sheet
    assert key.read_text(encoding="utf-8") == first_key
    assert "G-13" in first_sheet and "G-13" in first_key


def test_committed_sheet_matches_the_saved_run(tmp_path: Path):
    """A drift between the run and the committed sheet would invalidate the review."""

    sheet, key = tmp_path / "sheet.md", tmp_path / "key.md"
    export(RESULTS, sheet, key)

    committed_sheet = ROOT / "experiments" / "memory" / "REVIEW_SHEET_G13.md"
    committed_key = ROOT / "experiments" / "memory" / "REVIEW_ANSWER_KEY_G13.md"

    assert sheet.read_text(encoding="utf-8") == committed_sheet.read_text(encoding="utf-8")
    assert key.read_text(encoding="utf-8") == committed_key.read_text(encoding="utf-8")
