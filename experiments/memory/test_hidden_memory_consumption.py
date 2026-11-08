from experiments.memory.hidden_memory_consumption import build_cases, generic_runbook, memory_entries


def test_hidden_fixture_keeps_root_terms_out_of_incident_and_generic_runbook():
    for case in build_cases():
        generic = generic_runbook(case)["body"].lower()
        assert all(term.lower() not in case.summary.lower() for term in case.root_terms)
        assert all(term.lower() not in generic for term in case.root_terms)
        observation_text = " ".join(claim for _, claim in case.observations).lower()
        assert all(term.lower() not in observation_text for term in case.root_terms)


def test_hidden_fixture_contains_current_stale_and_deleted_memory_contract():
    known = [case for case in build_cases() if case.approved_id]
    assert known
    for case in known:
        entries = memory_entries(case)
        assert {entry["status"] for entry in entries} == {"active", "superseded", "tombstone"}
