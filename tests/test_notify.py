"""Slack escalation: channel routing, dedupe, message shape, secret handling (fake transport)."""

import json

import httpx
import pytest

from ces_agent.decision import decide
from ces_agent.notify import (Alert, AlertLog, Escalator, NotifyError, SlackWebhookNotifier, build_message,
                              parse_reason_field, route)
from ces_agent.scorer import Assessment
from ces_agent.zendesk import format_reason

URLS = {"SLACK_WEBHOOK_BILLING": "https://hooks.slack.test/B", "SLACK_WEBHOOK_HARDWARE": "https://hooks.slack.test/H",
        "SLACK_WEBHOOK_ONBOARDING": "https://hooks.slack.test/O"}


class Recorder:
    def __init__(self):
        self.sent = []

    def send(self, key, payload):
        self.sent.append((key, payload))


def _alert(tid=8, ces=6, topic="billing", review=False, reason="Fourth contact about the same refund.", signals=None):
    return Alert(tid, ces, topic, "high", reason, signals if signals is not None else [
        {"type": "repeat_contact", "evidence": "fourth ticket in 3 weeks"},
        {"type": "multiple_handoffs", "evidence": "moved Billing -> L2 -> Billing"},
        {"type": "long_wait", "evidence": "no reply for 6 days"},
        {"type": "repeated_explanation", "evidence": "explains the charge again"}], review,
        "https://x.zendesk.com/agent/tickets/8", "high")


def test_routing_by_topic_with_default_and_fallback():
    assert route("billing", URLS) == "SLACK_WEBHOOK_BILLING"
    assert route("hardware", URLS) == "SLACK_WEBHOOK_HARDWARE"
    assert route("onboarding", URLS) == "SLACK_WEBHOOK_ONBOARDING"
    assert route("other", URLS) == "SLACK_WEBHOOK_ONBOARDING"                      # no default set
    assert route("other", {**URLS, "SLACK_WEBHOOK_DEFAULT": "u"}) == "SLACK_WEBHOOK_DEFAULT"
    assert route("billing", {}) == "SLACK_WEBHOOK_BILLING"                       # no silent misrouting


def test_missing_team_webhook_fails_instead_of_misrouting(tmp_path):
    log = AlertLog(tmp_path / "a.sqlite3")
    n = SlackWebhookNotifier(env={"SLACK_WEBHOOK_ONBOARDING": "https://hooks.slack.test/O"},
                             transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")))
    esc = Escalator(n, log, env=n.env)
    assert esc.handle(_alert(topic="billing")) == "failed"
    assert log.rows(8)[-1][2:] == ("SLACK_WEBHOOK_BILLING", "failed", "SLACK_WEBHOOK_BILLING is not set")


def test_dedupe_first_alert_then_only_when_score_rises(tmp_path):
    rec = Recorder()
    esc = Escalator(rec, AlertLog(tmp_path / "a.sqlite3"), env=URLS)
    assert esc.handle(_alert(ces=5)) == "sent"
    assert esc.handle(_alert(ces=5)) == "skipped"         # same score: quiet
    assert esc.handle(_alert(ces=4)) == "skipped"         # lower: quiet
    assert esc.handle(_alert(ces=6)) == "sent"            # higher: post again
    assert esc.handle(_alert(tid=9, ces=5)) == "sent"     # another ticket is independent
    assert [k for k, _ in rec.sent] == ["SLACK_WEBHOOK_BILLING"] * 3
    rows = esc.log.rows(8)
    assert [r[3] for r in rows] == ["sent", "skipped", "skipped", "sent"] and rows[-1][4] == "score up from 5"
    # the log survives a restart
    assert AlertLog(tmp_path / "a.sqlite3").last_sent_ces(8) == 6


def test_failed_send_is_logged_and_retried_next_time(tmp_path):
    class Broken:
        def send(self, key, payload):
            raise NotifyError(f"{key} -> 404: no_service")

    log = AlertLog(tmp_path / "a.sqlite3")
    assert Escalator(Broken(), log, env=URLS).handle(_alert()) == "failed"
    assert Escalator(Recorder(), log, env=URLS).handle(_alert()) == "sent"   # a failure does not count as sent


def test_message_shape():
    msg = build_message(_alert(review=True))
    types = [b["type"] for b in msg["blocks"]]
    assert types == ["header", "section", "section", "context", "actions"]
    body = msg["blocks"][1]["text"]["text"]
    assert "CES 6/7 · billing · urgency high" in body and "Needs review" in body
    assert msg["blocks"][2]["text"]["text"].count("•") == 3                  # at most three signals
    assert msg["blocks"][-1]["elements"][0]["url"].endswith("/agent/tickets/8")
    assert "needs review" in msg["text"] and msg["text"].endswith("/agent/tickets/8")
    assert body.endswith("Zendesk: https://x.zendesk.com/agent/tickets/8")        # link survives copy-paste
    plain = build_message(_alert(review=False))
    assert [b["type"] for b in plain["blocks"]] == ["header", "section", "section", "actions"]


def test_message_masks_contact_details():
    a = _alert(reason="Customer jan.peeters@example.com called from +32 470 12 34 56 again.",
               signals=[{"type": "repeat_contact", "evidence": "mail from jan.peeters@example.com"}])
    dump = json.dumps(build_message(a))
    assert "jan.peeters" not in dump and "470" not in dump and "[email]" in dump and "[phone]" in dump
    keep = "Earliest contact #5 on 2026-12-05, ticket #44606, 12 days, 14.8 hours, order 2026/118"
    assert keep + "\nZendesk:" in build_message(_alert(reason=keep))["blocks"][1]["text"]["text"]
    for phone in ("+32 470 12 34 56", "0470 12 34 56", "02/123.45.67", "+32470123456"):
        assert "[phone]" in build_message(_alert(reason=f"Call {phone} now."))["blocks"][1]["text"]["text"]


def test_webhook_sender_posts_json_and_never_reveals_the_url(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    seen = []

    def handler(request):
        seen.append((str(request.url), json.loads(request.content)))
        if len(seen) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, text="ok")

    n = SlackWebhookNotifier(env=URLS, transport=httpx.MockTransport(handler))
    n.send("SLACK_WEBHOOK_BILLING", {"text": "hi"})
    assert [u for u, _ in seen] == ["https://hooks.slack.test/B"] * 2 and seen[-1][1] == {"text": "hi"}

    bad = SlackWebhookNotifier(env=URLS, transport=httpx.MockTransport(lambda r: httpx.Response(403, text="invalid_token")))
    with pytest.raises(NotifyError) as e:
        bad.send("SLACK_WEBHOOK_HARDWARE", {"text": "hi"})
    assert "SLACK_WEBHOOK_HARDWARE" in str(e.value) and "hooks.slack.test" not in str(e.value)

    def boom(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")
    with pytest.raises(NotifyError) as e:
        SlackWebhookNotifier(env=URLS, transport=httpx.MockTransport(boom)).send("SLACK_WEBHOOK_BILLING", {})
    assert "hooks.slack.test" not in str(e.value)
    with pytest.raises(NotifyError, match="SLACK_WEBHOOK_DEFAULT is not set"):
        SlackWebhookNotifier(env={}).send("SLACK_WEBHOOK_DEFAULT", {})


def test_reason_field_round_trip():
    a = Assessment(8, 6, "billing", "none", "high", [{"type": "repeat_contact", "evidence": "fourth ticket: same refund"},
                   {"type": "long_wait", "evidence": "6 days"}], "Fourth contact about one refund.", "high",
                   "llm", "m", "v1", "sha")
    reason, signals = parse_reason_field(format_reason(a, decide(6, "high", "high")))
    assert reason == "Fourth contact about one refund."
    assert signals == [{"type": "repeat contact", "evidence": "fourth ticket: same refund"},
                       {"type": "long wait", "evidence": "6 days"}]   # human labels, as in Slack


def test_agent_escalates_once_per_score(tmp_path):
    from pathlib import Path

    from ces_agent.agent import StateStore, process_ticket
    from ces_agent.scorer import StubScorer
    from ces_agent.zendesk import FakeZendesk

    zd = FakeZendesk(Path(__file__).resolve().parents[1] / "data/template/tickets.json")
    scorer, state = StubScorer(zd), StateStore(tmp_path / "s.json")
    rec = Recorder()
    esc = Escalator(rec, AlertLog(tmp_path / "a.sqlite3"), env=URLS)
    outs = [process_ticket(zd, scorer, state, t, escalator=esc) for t in zd.eval_ticket_ids]
    escalated = [o for o in outs if o.decision and o.decision.escalate]
    assert escalated and all(o.alert == "sent" for o in escalated)
    assert all(o.alert is None for o in outs if o.decision and not o.decision.escalate)
    assert len(rec.sent) == len(escalated)
    again = [process_ticket(zd, scorer, state, o.ticket_id, force=True, escalator=esc) for o in escalated]
    assert all(o.alert == "skipped" for o in again) and len(rec.sent) == len(escalated)


def test_signal_labels_match_the_count():
    from ces_agent.labels import signal_label
    assert signal_label("multiple_handoffs", "1 assignee change; note 'Reassigning to Billing'") == "handoff"
    assert signal_label("multiple_handoffs", "3 assignee changes") == "handoffs"
    assert signal_label("multiple_handoffs", "moved Billing -> L2") == "handoffs"
    assert signal_label("follow_ups", "1 follow-up after 2 days") == "follow-up"
    assert signal_label("repeat_contact", "1 earlier ticket") == "repeat contact"
    assert signal_label("something_new", "x") == "something new"
