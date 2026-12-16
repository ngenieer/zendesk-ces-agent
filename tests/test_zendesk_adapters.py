"""Adapter contract tests: FakeZendesk and RealZendesk (over a mocked HTTP transport) behave alike."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from ces_agent.decision import decide
from ces_agent.facts import compute_facts
from ces_agent.scorer import Assessment
from ces_agent.zendesk import NOTE_MARKER, REVIEW_TAG, FakeZendesk, RealZendesk
from ces_agent.zendesk_seed import Shifter

ROOT = Path(__file__).resolve().parents[1]


def _assessment(tid, ces=5, error=None):
    return Assessment(ticket_id=tid, ces=ces, topic="hardware", secondary_topic="none", urgency="high",
                      effort_signals=[{"type": "repeat_contact", "evidence": "2 earlier tickets"}],
                      reason="Third contact.", confidence="high", scorer="test", model="m",
                      prompt_version="v", input_sha="x", error=error)


# ------------------------------------------------------------------------------------- mock API

class MockZendesk:
    """Tiny in-memory Zendesk API for the endpoints RealZendesk uses."""

    def __init__(self):
        self.fields = [{"id": 1, "title": "Subject", "type": "subject"}]
        self.requests: list[tuple[str, str, dict | None]] = []
        self.fail_once_429 = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path.replace("/api/v2", ""), request.method
        body = json.loads(request.content) if request.content else None
        self.requests.append((method, path, body))
        if path == "/tickets/7.json" and method == "GET":
            if self.fail_once_429:
                self.fail_once_429 = False
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"ticket": {"id": 7, "requester_id": 50, "subject": "s", "status": "open",
                                                        "created_at": "2026-11-30T09:00:00Z", "via": {"channel": "email"}}})
        if path == "/tickets/7/comments.json":
            if request.url.params.get("page") == "2":
                return httpx.Response(200, json={"comments": [
                    {"id": 2, "author_id": 50, "public": True, "body": "any update?", "created_at": "2026-11-30T12:00:00Z"}],
                    "next_page": None})
            return httpx.Response(200, json={"comments": [
                {"id": 1, "author_id": 50, "public": True, "body": "help", "created_at": "2026-11-30T09:00:00Z"}],
                "next_page": "https://x.zendesk.com/api/v2/tickets/7/comments.json?page=2"})
        if path == "/tickets/7/audits.json":
            return httpx.Response(200, json={"audits": [
                {"events": [{"field_name": "group_id", "previous_value": None, "value": "10"}]},
                {"events": [{"field_name": "group_id", "previous_value": "10", "value": "11"}]},
                {"events": [{"field_name": "group_id", "previous_value": "11", "value": "12"},
                            {"field_name": "assignee_id", "previous_value": "3", "value": "4"}]},
            ], "next_page": None})
        if path == "/users/50/tickets/requested.json":
            return httpx.Response(200, json={"tickets": [
                {"id": 7, "created_at": "2026-11-30T09:00:00Z", "subject": "s", "requester_id": 50},
                {"id": 5, "created_at": "2026-11-25T09:00:00Z", "subject": "earlier", "requester_id": 50}],
                "next_page": None})
        if path == "/ticket_fields.json" and method == "GET":
            return httpx.Response(200, json={"ticket_fields": self.fields, "next_page": None})
        if path == "/ticket_fields.json" and method == "POST":
            f = {"id": 100 + len(self.fields), **body["ticket_field"]}
            self.fields.append(f)
            return httpx.Response(201, json={"ticket_field": f})
        if path == "/tickets/7.json" and method == "PUT":
            return httpx.Response(200, json={"ticket": {"id": 7}})
        return httpx.Response(404, json={"error": "not mocked", "path": path})


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    api = MockZendesk()
    return RealZendesk("x", "a@example.com", "t", transport=httpx.MockTransport(api)), api


def test_real_get_ticket_merges_comments_and_audits_with_paging_and_retry(real):
    zd, api = real
    t = zd.get_ticket(7)
    assert [c["body"] for c in t["comments"]] == ["help", "any update?"]
    assert len(t["audits"]) == 3
    assert sum(1 for m, p, _ in api.requests if p == "/tickets/7.json") == 2  # one 429, then success
    f = compute_facts(t, zd.requester_tickets(50), datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert f.assignee_changes == 2           # two group handoffs; the first group set is routing
    assert f.recent_prior_tickets == 1 and f.customer_follow_ups == 1


def test_real_ensure_fields_creates_once_then_reuses(real):
    zd, api = real
    ids = zd.ensure_fields()
    assert set(ids) == {"ces_score", "ces_topic", "ces_urgency"}
    created = [b["ticket_field"] for m, p, b in api.requests if m == "POST"]
    assert [f["type"] for f in created] == ["integer", "tagger", "tagger"]
    assert {o["value"] for o in created[1]["custom_field_options"]} == {
        "ces_topic_billing", "ces_topic_hardware", "ces_topic_onboarding", "ces_topic_other"}
    # a second client finds them by title instead of creating duplicates
    zd2 = RealZendesk("x", "a@example.com", "t", transport=httpx.MockTransport(api))
    assert zd2.ensure_fields() == ids
    assert len([1 for m, p, b in api.requests if m == "POST"]) == 3


def test_real_write_assessment_is_one_update_with_private_note(real):
    zd, api = real
    a = _assessment(7, ces=5)
    zd.write_assessment(7, a, decide(a.ces, a.urgency, a.confidence))
    puts = [b["ticket"] for m, p, b in api.requests if m == "PUT"]
    assert len(puts) == 1
    t = puts[0]
    assert t["comment"]["public"] is False and t["comment"]["body"].startswith(NOTE_MARKER)
    assert {cf["value"] for cf in t["custom_fields"]} == {5, "ces_topic_hardware", "ces_urgency_high"}
    assert REVIEW_TAG in t["additional_tags"]


def test_real_failed_score_writes_note_but_no_fields(real):
    zd, api = real
    a = _assessment(7, ces=0, error="stop_reason=refusal")
    zd.write_assessment(7, a, decide(0, "", "", a.error))
    t = [b["ticket"] for m, p, b in api.requests if m == "PUT"][0]
    assert "custom_fields" not in t and "Scoring failed" in t["comment"]["body"]


def test_fake_write_assessment_matches_contract(tmp_path):
    zd = FakeZendesk(ROOT / "data/template/tickets.json", state_path=tmp_path / "state.json")
    tid = zd.eval_ticket_ids[0]
    a = _assessment(tid, ces=4)
    zd.write_assessment(tid, a, decide(a.ces, a.urgency, a.confidence))
    t = zd.get_ticket(tid)
    assert {cf["id"]: cf["value"] for cf in t["custom_fields"]} == {"ces_score": 4, "ces_topic": "hardware", "ces_urgency": "high"}
    assert t["comments"][-1]["public"] is False and t["comments"][-1]["body"].startswith(NOTE_MARKER)
    assert REVIEW_TAG in t["tags"]
    assert json.loads((tmp_path / "state.json").read_text())  # persisted separately
    # the dataset file itself is untouched
    orig = json.loads((ROOT / "data/template/tickets.json").read_text())
    assert next(x for x in orig["tickets"] if x["id"] == tid)["tags"] == []


def test_seed_shifter_moves_timestamps_and_written_dates():
    ref = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)
    s = Shifter(ref, datetime(2026, 12, 17, 13, 5, tzinfo=timezone.utc))
    assert s.days == 16
    assert s.ts("2026-11-30T13:00:00Z") == "2026-12-16T13:00:00Z"
    assert s.text("We reopen on Friday 4 December.") == "We reopen on Sunday 20 December."
