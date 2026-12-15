from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_showcase_docs_keep_the_main_demo_contract_visible():
    demo = (ROOT / "docs" / "demo-runbook.md").read_text(encoding="utf-8")
    card = (ROOT / "docs" / "showcase-card.md").read_text(encoding="utf-8")
    for marker in ("triage", "policy_gate", "artifact_hash", "simulate", "postmortem"):
        assert marker in demo
    for marker in ("0.6667", "1.0000", "6/6", "隔离 CI", "23 passed", "19 correct"):
        assert marker in card
