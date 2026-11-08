from fsm_spike import ExplicitFSM, State, run_crash_replay


def test_fsm_pauses_and_resumes_with_evidence():
    fsm = ExplicitFSM()
    state = fsm.run_until_pause(State("inc-1", "error storm"))
    assert state.status == "WAITING_APPROVAL"
    assert state.pending_action == "pause_latest_rollout"
    assert len(state.evidence) == 3
    resumed = fsm.resume(state.checkpoint(), approved=True)
    assert resumed.status == "COMPLETED"
    assert resumed.approved is True


def test_crash_replay_does_not_duplicate_evidence():
    result = run_crash_replay()
    assert result["status"] == "COMPLETED"
    assert result["evidence_count"] == result["unique_citations"] == 3

