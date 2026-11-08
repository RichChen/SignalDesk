from durable_spike import run_case


def test_crash_recovery_is_idempotent():
    result = run_case("crash", "evidence")
    assert result["status"] == "COMPLETED"
    assert result["duplicate_safe"] is True


def test_duplicate_inputs_do_not_duplicate_side_effects():
    for result in (run_case("webhook", duplicate_webhook=True), run_case("approval", duplicate_approval=True)):
        assert result["side_effect_count"] == 1
        assert result["evidence"] == 3

