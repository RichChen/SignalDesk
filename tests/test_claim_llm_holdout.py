"""Offline tests for the LLM-verifier holdout arm.

The network path lives in ``main()``; these tests inject a provider so the suite
stays hermetic and free.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.claim_holdout_eval import build_fixture
from experiments.rag.claim_llm_holdout import (
    ARMS,
    build_prompt,
    combine,
    parse_verdict,
    run,
    score_rows,
)


def _verdict_body(status: str, reason: str = "fake") -> dict:
    return {
        "choices": [{"message": {"content": json.dumps({"status": status, "reason": reason})}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }


def test_combine_is_conservative():
    assert combine("supported", "supported") == ("supported", "both_supported")
    assert combine("supported", "unsupported")[0] == "unsupported"
    assert combine("unsupported", "supported")[0] == "unsupported"
    assert combine("partial", "supported")[0] == "partial"
    assert combine("partial", "partial")[0] == "partial"


def test_parse_verdict_accepts_object_payload():
    assert parse_verdict(_verdict_body("supported"))[0] == "supported"
    assert parse_verdict(_verdict_body("UNSUPPORTED", "unit_conflict")) == ("unsupported", "unit_conflict")


def test_parse_verdict_rejects_unknown_status():
    status, reason = parse_verdict(_verdict_body("probably"))

    assert status == "partial"
    assert reason.startswith("invalid_status")


def test_prompt_never_contains_the_expected_label():
    sources, cases = build_fixture()
    catalog = {source.source_id: source for source in sources}
    case = cases[0]
    cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]

    prompt = build_prompt(case.claim, cited)

    assert case.claim.text in prompt
    assert case.expected not in prompt.split("output_schema")[0]
    assert "expected" not in prompt


def test_gate_only_run_has_no_llm_rows():
    result = run(None)

    assert result["arms"] == ["hardened"]
    assert len(result["rows"]) == result["cases"]
    assert result["metrics"]["hardened"]["status_accuracy"] >= 0.0


def test_run_with_injected_provider_produces_three_arms():
    calls: list[str] = []

    def provider(system: str, prompt: str):
        calls.append(prompt)
        return _verdict_body("supported", "fake_supported"), 1.0

    result = run(provider)

    assert set(result["arms"]) == set(ARMS)
    assert len(calls) == result["cases"]
    for arm in ARMS:
        metrics = result["metrics"][arm]
        assert 0.0 <= metrics["status_accuracy"] <= 1.0
        assert 0.0 <= metrics["unsupported_false_accept"] <= 1.0
        assert "by_category" in metrics
    # A verifier that says "supported" everywhere must have a higher false-accept
    # than the deterministic gate alone, otherwise the metric is broken.
    assert result["metrics"]["llm"]["unsupported_false_accept"] >= result["metrics"]["hardened"]["unsupported_false_accept"]


def test_provider_exception_degrades_to_partial_without_crashing():
    def provider(system: str, prompt: str):
        raise RuntimeError("network down")

    result = run(provider)

    llm_rows = [row for row in result["rows"] if row["arm"] == "llm"]
    assert llm_rows
    assert all(row["predicted"] == "partial" for row in llm_rows)
    assert all(row["reason"].startswith("error:") for row in llm_rows)


def test_score_rows_ignores_unknown_arms():
    assert score_rows([], "llm") == {}
