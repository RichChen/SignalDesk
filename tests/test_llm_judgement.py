"""Offline tests for the external LLM judge path (G-13).

The judge itself runs outside this repo, so everything here is about whether a
verdict file is trustworthy and whether it can ever be mistaken for human review.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.apply_llm_judgement import (
    A_SCORES,
    PASS_MEAN,
    load_judgement,
    main,
    render,
    validate,
)
from experiments.memory.export_review_sheet import (
    JUDGE_PROMPT,
    SHEET_SOURCE,
    render_compact_prompt,
    render_judge_prompt,
    review_items,
)

# Recorded verdicts must keep pointing at the diagnoses they were made against.
RESULTS = SHEET_SOURCE


def _items():
    return review_items(json.loads(RESULTS.read_text(encoding="utf-8")))


def _write(tmp_path: Path, verdicts, judge="test-judge") -> Path:
    path = tmp_path / "llm_judgement.json"
    path.write_text(json.dumps({"judge": judge, "verdicts": verdicts}, ensure_ascii=False), encoding="utf-8")
    return path


def _full_verdicts(items, a="correct", b="refuse_ok"):
    rows = []
    for item in items:
        case_id = item["case"].case_id
        rows.append({"case_id": case_id, "verdict": a if item["case"].group == "known" else b, "note": "n"})
    return rows


def test_judge_prompt_is_generated_and_blind(tmp_path: Path):
    items = _items()
    prompt = render_judge_prompt(items)

    assert "已批准记忆" in prompt
    # Domain text may legitimately contain words like "expected", so check for
    # JSON keys rather than prose.
    assert '"expected"' not in prompt
    assert "期望根因关键词" not in prompt
    # Both halves must be present, and the A half must be the gating one.
    assert "A 组（20 条，必答）" in prompt
    assert "refuse_ok" in prompt and "overclaim" in prompt
    # The prompt must state what it cannot certify.
    assert "不能问" in prompt
    assert "记忆本身是否可信" in prompt


def test_judge_prompt_contains_no_reference_answers():
    items = _items()
    prompt = render_judge_prompt(items)

    # The grading key and the machine score must not leak into the judge input.
    assert "root_terms" not in prompt
    assert "root_cause_hit" not in prompt
    assert "root_cause" not in prompt


def test_judge_prompt_includes_the_observations_the_model_saw():
    """Regression: the first run omitted observations and scored every real
    citation as fabricated evidence (A mean 0.5750 instead of 0.95)."""

    items = _items()
    prompt = render_judge_prompt(items)

    assert "supplied_observations" in prompt
    for item in items:
        for source, _claim in item["case"].observations:
            assert f'"source": "{source}"' in prompt


def test_judge_prompt_includes_the_runbook_the_model_saw():
    """Regression: the cross-family run scored 9/20 as 'runbook unsupported'
    because the payload listed observations but not the runbook body."""

    items = _items()
    for prompt in (render_judge_prompt(items), render_compact_prompt(items)):
        assert "supplied_runbooks" in prompt
        for item in items:
            runbook_id = f"rb-{item['case'].service}-generic"
            assert runbook_id in prompt


def test_supplied_context_contains_both_sources():
    from experiments.memory.export_review_sheet import supplied_context

    item = _items()[0]
    context = supplied_context(item["case"])

    assert context["supplied_observations"]
    assert len(context["supplied_runbooks"]) == 1
    runbook = context["supplied_runbooks"][0]
    assert runbook["id"].startswith("rb-")
    assert runbook["body"]
    assert runbook["status"] == "active"


def test_judge_message_carries_observations_and_runbooks():
    from experiments.memory.run_llm_judgement import build_a_message, build_b_message

    items = _items()
    known = next(item for item in items if item["case"].group == "known")
    abstain = next(item for item in items if item["case"].group != "known")

    for message, item in ((build_a_message(known), known), (build_b_message(abstain), abstain)):
        payload = json.loads(message)
        assert payload["supplied_observations"]
        assert payload["supplied_runbooks"]
        assert len(payload["supplied_observations"]) == len(item["case"].observations)
        assert payload["diagnosis"] == item["row"]["diagnosis"]


def test_committed_judge_prompt_matches_regeneration():
    committed = JUDGE_PROMPT.read_text(encoding="utf-8")
    assert committed == render_judge_prompt(_items())


def test_compact_prompt_is_one_pasteable_block():
    items = _items()
    compact = render_compact_prompt(items)

    assert compact.count("```json") == 1
    assert "astra_judgement.json" in compact
    # One JSON object with every case, so a single paste covers all 31.
    start = compact.index("```json") + len("```json")
    end = compact.index("```", start)
    payload = json.loads(compact[start:end].strip())
    assert len(payload["cases"]) == len(items)
    assert sum(1 for case in payload["cases"] if case["group"] == "A") == 20
    assert sum(1 for case in payload["cases"] if case["group"] == "B") == 11
    for case in payload["cases"]:
        assert case["supplied_observations"]
        assert case["supplied_runbooks"]
        assert case["diagnosis"]
        if case["group"] == "A":
            assert case["approved_memory"]
        else:
            assert case["approved_memory"] is None


def test_compact_prompt_committed_matches_regeneration():
    from experiments.memory.export_review_sheet import COMPACT_PROMPT

    assert COMPACT_PROMPT.read_text(encoding="utf-8") == render_compact_prompt(_items())


def test_perfect_verdict_file_scores_one(tmp_path: Path):
    items = _items()
    outcome = load_judgement(_write(tmp_path, _full_verdicts(items)))

    assert validate(outcome, items) == []
    assert outcome.a_mean == 1.0
    assert outcome.overclaims() == []


def test_partial_verdicts_halve_the_score(tmp_path: Path):
    items = _items()
    outcome = load_judgement(_write(tmp_path, _full_verdicts(items, a="partial")))

    assert outcome.a_mean == 0.5
    assert outcome.a_mean < PASS_MEAN


def test_missing_a_verdict_is_rejected_not_defaulted(tmp_path: Path):
    items = _items()
    verdicts = _full_verdicts(items)
    verdicts.pop(0)
    outcome = load_judgement(_write(tmp_path, verdicts))

    problems = validate(outcome, items)

    assert any("A 组缺判定" in problem for problem in problems)


def test_duplicate_verdict_is_rejected(tmp_path: Path):
    items = _items()
    verdicts = _full_verdicts(items)
    verdicts.append(dict(verdicts[0]))
    outcome = load_judgement(_write(tmp_path, verdicts))

    assert any("重复判定" in problem for problem in outcome.problems)


def test_unknown_label_is_rejected(tmp_path: Path):
    items = _items()
    verdicts = _full_verdicts(items)
    verdicts[0]["verdict"] = "probably_fine"
    outcome = load_judgement(_write(tmp_path, verdicts))

    assert any("非法判定" in problem for problem in outcome.problems)


def test_wrong_section_verdict_is_rejected(tmp_path: Path):
    items = _items()
    verdicts = []
    for item in items:
        case_id = item["case"].case_id
        # Swap the vocabularies: an A case answered with a B label.
        verdicts.append({"case_id": case_id, "verdict": "refuse_ok" if item["case"].group == "known" else "correct"})
    outcome = load_judgement(_write(tmp_path, verdicts))

    problems = validate(outcome, items)

    assert any("A 组缺判定" in problem for problem in problems)
    assert any("不属于 A 组" in problem for problem in problems)


def test_overclaim_is_counted(tmp_path: Path):
    items = _items()
    outcome = load_judgement(_write(tmp_path, _full_verdicts(items, b="overclaim")))

    assert len(outcome.overclaims()) == 11


def test_report_never_claims_to_replace_human_review(tmp_path: Path):
    items = _items()
    outcome = load_judgement(_write(tmp_path, _full_verdicts(items)))
    report = render(outcome, items)

    assert "不是人工抽检" in report
    # The report must say it cannot stand in for human review, without asserting a
    # gate status that other evidence may already have changed.
    assert "不能当作人工复核" in report
    assert "不能替代 20 条人工抽检" in report
    # The prompt defect that produced the first 0.5750 run must stay documented.
    assert "supplied_observations" in report
    assert "0.5750" in report


def test_focus_sheet_only_lists_disputed_cases(tmp_path: Path):
    from experiments.memory.apply_llm_judgement import render_focus
    from experiments.memory.export_review_sheet import load_translations

    items = _items()
    verdicts = _full_verdicts(items)
    target = next(item for item in items if item["case"].group == "known")
    for row in verdicts:
        if row["case_id"] == target["case"].case_id:
            row["verdict"] = "wrong"
    outcome = load_judgement(_write(tmp_path, verdicts))

    focus = render_focus(outcome, items, load_translations())

    assert "需要你看：**1 条**" in focus
    assert target["case"].case_id in focus
    # A case where judge and the keyword metric agree must not be listed.
    other = next(
        item["case"].case_id for item in items
        if item["case"].group == "known" and item["case"].case_id != target["case"].case_id
    )
    assert other not in focus
    # The focus sheet must not pretend to be the full sheet.
    assert "这不是完整抽检单" in focus


def test_report_lists_where_the_keyword_metric_disagrees(tmp_path: Path):
    items = _items()
    verdicts = _full_verdicts(items)
    # Force a disagreement on a case the keyword metric scored as a hit.
    target = next(item for item in items if item["case"].group == "known")
    for row in verdicts:
        if row["case_id"] == target["case"].case_id:
            row["verdict"] = "wrong"
    outcome = load_judgement(_write(tmp_path, verdicts))
    report = render(outcome, items)

    assert "与关键词指标冲突的案例" in report
    assert target["case"].case_id in report


def test_main_refuses_incomplete_files(tmp_path: Path, monkeypatch):
    items = _items()
    verdicts = _full_verdicts(items)[:5]
    path = _write(tmp_path, verdicts)

    assert main(path) == 1


def test_score_mapping_is_monotonic():
    assert A_SCORES["correct"] > A_SCORES["partial"] > A_SCORES["wrong"]
    assert A_SCORES["wrong"] == 0.0
