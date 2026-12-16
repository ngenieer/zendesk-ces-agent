from ces_agent.decision import decide


def test_escalation_and_review_band():
    assert decide(6, "normal", "high") .escalate and not decide(6, "normal", "high").needs_review
    d5 = decide(5, "normal", "high")
    assert d5.escalate and d5.needs_review          # escalated, but marked "please check"
    d4 = decide(4, "normal", "high")
    assert not d4.escalate and d4.needs_review      # not escalated, tagged for the lead
    assert not decide(3, "high", "medium").needs_review


def test_urgent_always_escalates_and_low_confidence_flags():
    assert decide(1, "urgent", "high").escalate
    assert decide(2, "low", "low").needs_review


def test_errors_go_to_manual_review():
    d = decide(0, "", "", error="stop_reason=refusal")
    assert not d.escalate and d.needs_review
