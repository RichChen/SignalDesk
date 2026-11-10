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
    SHEET_SOURCE,
    export,
    load_translations,
    render_compact_sheet_zh,
    render_key,
    render_sheet,
    render_sheet_zh,
    review_items,
)
from experiments.memory.score_review_sheet import parse

# The sheet of record is generated from a frozen snapshot, not from the live run:
# a later experiment must not rewrite the diagnoses under recorded verdicts.
RESULTS = SHEET_SOURCE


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


def test_chinese_translation_covers_every_reviewed_case():
    items = review_items(_payload())
    translations = load_translations()

    missing = [item["case"].case_id for item in items if item["case"].case_id not in translations]
    assert missing == []
    # Extra keys are allowed only if they belong to the same case set.
    assert set(translations) <= {item["case"].case_id for item in items}


def test_chinese_translation_matches_the_english_shape():
    items = review_items(_payload())
    translations = load_translations()

    for item in items:
        case = item["case"]
        zh = translations[case.case_id]
        assert len(zh["observations"]) == len(case.observations)
        assert [source for source, _ in zh["observations"]] == [source for source, _ in case.observations]
        assert zh["diagnosis"].strip()
        assert zh["summary"].strip()
        if case.group == "known":
            assert zh["memory"] and zh["memory"].strip()
        else:
            assert zh["memory"] is None


def test_chinese_translation_is_actually_chinese():
    translations = load_translations()

    def has_cjk(text: str) -> bool:
        return any("\u4e00" <= char <= "\u9fff" for char in text)

    for case_id, zh in translations.items():
        assert has_cjk(zh["summary"]), case_id
        assert has_cjk(zh["diagnosis"]), case_id
        assert has_cjk(zh["memory"]) if zh["memory"] else True, case_id


def test_missing_translation_fails_loudly():
    items = review_items(_payload())
    partial = load_translations()
    partial.pop(items[0]["case"].case_id)

    try:
        render_sheet_zh(items, partial)
    except KeyError as exc:
        assert items[0]["case"].case_id in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("a missing translation must not silently fall back to English")


def test_chinese_sheet_keeps_the_english_original_inline():
    items = review_items(_payload())
    sheet = render_sheet_zh(items, load_translations())

    assert "英文原文" in sheet
    # The memory and diagnosis originals must both survive translation.
    for item in items:
        row = item["row"]
        assert row["diagnosis"] in sheet


def test_chinese_sheet_is_still_blind():
    items = review_items(_payload())
    sheet = render_sheet_zh(items, load_translations())

    assert "期望根因关键词" not in sheet
    assert "REVIEW_ANSWER_KEY_G13.md" in sheet


def test_chinese_sheet_parses_with_the_scorer():
    items = review_items(_payload())
    text = render_sheet_zh(items, load_translations())

    report = parse(text)

    assert len(report.items) == len(items)
    assert [item.case_id for item in report.items] == [item["case"].case_id for item in items]
    assert len(report.unresolved()) == len(items)
    assert text.count("[ ] 正确") == 20
    assert text.count("[ ] 应当拒答") == 11


def test_committed_chinese_sheet_matches_regeneration(tmp_path: Path):
    sheet, key = tmp_path / "sheet.md", tmp_path / "key.md"
    export(RESULTS, sheet, key)

    committed = ROOT / "experiments" / "memory" / "REVIEW_SHEET_G13_ZH.md"
    regenerated = render_sheet_zh(review_items(_payload()), load_translations())

    assert committed.read_text(encoding="utf-8") == regenerated


def test_compact_sheet_is_scannable_and_still_scoreable():
    """The compact sheet must be the same review, only shorter.

    It is easy to make a "compact" sheet that quietly drops a case or changes a
    label, so this pins the item count, the choices and the size reduction.
    """

    items = review_items(_payload())
    compact = render_compact_sheet_zh(items, load_translations())

    report = parse(compact)
    assert len(report.items) == len(items)
    assert [item.case_id for item in report.items] == [item["case"].case_id for item in items]
    assert len(report.a_items()) == 20
    assert len(report.b_items()) == 11
    assert compact.count("[ ] 正确") == 20
    assert compact.count("[ ] 应当拒答") == 11
    # Every case is present even before it is ticked.
    assert len(report.unresolved()) == len(items)

    full = render_sheet_zh(items, load_translations())
    assert len(compact) < len(full) / 2


def test_compact_sheet_stays_blind_and_points_at_the_full_sheet():
    compact = render_compact_sheet_zh(review_items(_payload()), load_translations())

    assert "期望根因关键词" not in compact
    assert "REVIEW_ANSWER_KEY_G13.md" not in compact
    # It truncates the diagnosis, so it must say where the full text lives.
    assert "REVIEW_SHEET_G13_ZH.md" in compact
    assert "…" in compact


def test_compact_sheet_flags_the_case_where_the_machine_metric_is_wrong():
    compact = render_compact_sheet_zh(review_items(_payload()), load_translations())

    assert "与旧指标冲突" in compact
    flagged = [line for line in compact.splitlines() if "与旧指标冲突" in line]
    assert len(flagged) == 1
    # Only the refusal that the keyword metric still scores as a hit qualifies.
    assert "[x]" not in flagged[0]


def test_compact_sheet_refuses_to_render_without_a_translation():
    items = review_items(_payload())
    partial = load_translations()
    partial.pop(items[0]["case"].case_id)

    try:
        render_compact_sheet_zh(items, partial)
    except KeyError as exc:
        assert items[0]["case"].case_id in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("a missing translation must not silently fall back to English")


def test_committed_compact_sheet_matches_regeneration():
    from experiments.memory.export_review_sheet import COMPACT_SHEET
    from experiments.memory.score_review_sheet import normalise_ticks

    committed = COMPACT_SHEET.read_text(encoding="utf-8")
    # The reviewer fills this file in, so the ticks are data. Compare the
    # structure with the ticks cleared, otherwise a filled sheet looks like drift.
    assert normalise_ticks(committed) == normalise_ticks(
        render_compact_sheet_zh(review_items(_payload()), load_translations())
    )


def test_export_to_a_temp_path_does_not_touch_the_committed_artefacts(tmp_path: Path):
    """Running the tests must never rewrite a sheet a human has filled in.

    ``export`` used to write the Chinese sheet, the compact sheet and the two judge
    prompts unconditionally, even when the caller asked for nothing but a temp copy.
    A test run therefore regenerated the compact sheet and erased the reviewer's
    ticks — a read-only looking test destroying the artefact it was checking.
    """

    from experiments.memory.export_review_sheet import (
        COMPACT_PROMPT,
        COMPACT_SHEET,
        JUDGE_PROMPT,
        ZH_SHEET,
    )

    watched = [COMPACT_SHEET, ZH_SHEET, JUDGE_PROMPT, COMPACT_PROMPT]
    before = {path: path.read_bytes() for path in watched}

    sheet, key = tmp_path / "sheet.md", tmp_path / "key.md"
    export(RESULTS, sheet, key)

    for path in watched:
        assert path.read_bytes() == before[path], f"{path.name} was rewritten by a temp export"


def test_committed_compact_sheet_keeps_the_reviewer_ticks():
    """The filled compact sheet is a record, not a template.

    If this fails because the file lost its ticks, do not just re-tick it: find out
    what rewrote it (``export`` used to) and fix that first.
    """

    from experiments.memory.export_review_sheet import COMPACT_SHEET
    from experiments.memory.score_review_sheet import parse

    report = parse(COMPACT_SHEET.read_text(encoding="utf-8"))

    assert report.problems == []
    assert report.unresolved() == []
    assert len(report.a_items()) == 20
    assert len(report.b_items()) == 11


def test_answer_key_flags_where_the_keyword_metric_fails():
    items = review_items(_payload())
    key = render_key(items)

    assert "代理指标已经失效的地方" in key
    failed = [
        item["case"].case_id
        for item in items
        if float(item["row"].get("abstained") or 0) == 1.0 and float(item["row"]["root_cause_hit"]) == 1.0
    ]
    # At least one known case is a refusal that the keyword metric still scored as a hit.
    assert failed
    for case_id in failed:
        assert case_id in key
