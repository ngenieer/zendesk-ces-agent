import pytest

from ces_agent.dataset.labeling import Factors, label


@pytest.mark.parametrize(
    "factors, ces, urgency",
    [
        # worked examples from data/labeling_rules.md
        (Factors("terminal_wont_boot", outage_during_hours=True, emotion=3), 2, "urgent"),
        (Factors("payout_missing", emotion=3), 1, "high"),
        (Factors("printer_offline", prior_contacts=3, resolution_delay_days=5), 5, "normal"),
        (Factors("menu_import_fails", prior_contacts=1, handoffs=3, follow_ups=2, resolution_delay_days=6), 6, "normal"),
        (Factors("card_reader_declines", prior_contacts=1, resolution_delay_days=3, channel_switches=1,
                 repeated_explanation=True, outage_during_hours=True, emotion=1), 6, "urgent"),
    ],
)
def test_worked_examples(factors, ces, urgency):
    g = label(factors)
    assert (g.ces, g.urgency) == (ces, urgency)


def test_emotion_and_language_never_change_labels():
    base = Factors("double_charge", prior_contacts=2, handoffs=2, resolution_delay_days=4)
    labels = {
        (label(Factors(**{**base.__dict__, "emotion": e, "language": lang})).ces,
         label(Factors(**{**base.__dict__, "emotion": e, "language": lang})).urgency)
        for e in range(4) for lang in ("fluent", "limited")
    }
    assert len(labels) == 1


def test_ces_capped_at_7():
    f = Factors("terminal_wont_boot", prior_contacts=5, handoffs=5, follow_ups=5, resolution_delay_days=20,
                channel_switches=3, repeated_explanation=True, outage_during_hours=True)
    assert label(f).ces == 7


def test_one_handoff_and_one_follow_up_are_normal():
    assert label(Factors("fee_question", handoffs=1, follow_ups=1)).ces == 1


def test_two_topics_uses_primary_topic_and_worst_impact():
    g = label(Factors("feature_request", secondary_issue="double_charge"))
    assert (g.topic, g.secondary_topic, g.urgency) == ("other", "billing", "high")


@pytest.mark.parametrize(
    "factors",
    [
        Factors("printer_offline", outage_during_hours=True),          # outage needs a blocking issue
        Factors("double_charge", secondary_issue="payout_missing"),     # same topic twice
        Factors("double_charge", prior_contacts=2, resolution_delay_days=2),  # history older than delay
        Factors("nope"),
        Factors("double_charge", emotion=4),
    ],
)
def test_invalid_factors_rejected(factors):
    with pytest.raises(ValueError):
        label(factors)
