from offline_bandit import ContextualBandit, build_trajectories, context_key, run, train_bandit


def test_contextual_bandit_replay_is_deterministic():
    first = run(count=120, seed=7)
    second = run(count=120, seed=7)
    assert first == second
    assert first["policies"]["contextual_ucb"]["direct_replay"]["hit_rate"] >= first["policies"]["random"]["direct_replay"]["hit_rate"]


def test_bandit_actions_are_candidates_and_state_has_context():
    traces = build_trajectories(count=40, seed=3)
    bandit = train_bandit(traces[:20], seed=3)
    for trace in traces[20:]:
        assert context_key(trace["state_json"])
        assert bandit.select(trace["state_json"], explore=False) in trace["candidate_actions"]
