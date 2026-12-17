"""Adapter contract tests: FakeZendesk and RealZendesk (over a mocked HTTP transport) behave alike."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from ces_agent.decision import decide
from ces_agent.facts import compute_facts
from ces_agent.scorer import Assessment
from ces_agent.zendesk import (NOTE_MARKER, REVIEW_TAG, FakeZendesk, OAuthClientCredentials, RealZendesk,
                               ZendeskError)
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
                                                        "created_at": "2026-11-30T09:00:00Z", "via": {"channel": "email"},
                                                        "tags": ["vip", "ces_topic_billing", "ces_escalated"]}})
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
    return RealZendesk("x", ("a@example.com/token", "t"), transport=httpx.MockTransport(api)), api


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
    assert set(ids) == {"ces_score", "ces_topic", "ces_urgency", "ces_reason"}
    created = [b["ticket_field"] for m, p, b in api.requests if m == "POST"]
    assert [f["type"] for f in created] == ["integer", "tagger", "tagger", "textarea"]
    assert all(f["visible_in_portal"] is False for f in created)
    assert {o["value"] for o in created[1]["custom_field_options"]} == {
        "ces_topic_billing", "ces_topic_hardware", "ces_topic_onboarding", "ces_topic_other"}
    # a second client finds them by title instead of creating duplicates
    zd2 = RealZendesk("x", ("a@example.com/token", "t"), transport=httpx.MockTransport(api))
    assert zd2.ensure_fields() == ids
    assert len([1 for m, p, b in api.requests if m == "POST"]) == 4


def test_real_write_assessment_is_one_update_with_private_note(real):
    zd, api = real
    a = _assessment(7, ces=5)
    zd.write_assessment(7, a, decide(a.ces, a.urgency, a.confidence))
    puts = [b["ticket"] for m, p, b in api.requests if m == "PUT"]
    assert len(puts) == 1                     # (plus one GET for the current tags)
    t = puts[0]
    assert "comment" not in t                 # a comment would make Zendesk auto-assign the ticket
    vals = {cf["value"] for cf in t["custom_fields"]}
    assert {5, "ces_topic_hardware", "ces_urgency_high"} <= vals
    reason = next(v for v in vals if isinstance(v, str) and v.startswith("CES 5/7"))
    assert "NEEDS REVIEW" in reason
    # full list: other tags kept, stale tagger tag and flags replaced, no additional_tags
    assert t["tags"] == ["vip", REVIEW_TAG, "ces_escalated"] and "additional_tags" not in t


def test_real_failed_score_writes_note_but_no_fields(real):
    zd, api = real
    a = _assessment(7, ces=0, error="stop_reason=refusal")
    zd.write_assessment(7, a, decide(0, "", "", a.error))
    t = [b["ticket"] for m, p, b in api.requests if m == "PUT"][0]
    assert "comment" not in t and len(t["custom_fields"]) == 1          # only the reason field
    assert t["custom_fields"][0]["value"].startswith("Scoring failed")
    assert t["tags"] == ["vip", "ces_topic_billing", REVIEW_TAG]  # fields untouched -> their tag stays


def test_fake_write_assessment_matches_contract(tmp_path):
    zd = FakeZendesk(ROOT / "data/template/tickets.json", state_path=tmp_path / "state.json")
    tid = zd.eval_ticket_ids[0]
    a = _assessment(tid, ces=4)
    zd.write_assessment(tid, a, decide(a.ces, a.urgency, a.confidence))
    t = zd.get_ticket(tid)
    cf = {c["id"]: c["value"] for c in t["custom_fields"]}
    assert {k: cf[k] for k in ("ces_score", "ces_topic", "ces_urgency")} == {"ces_score": 4, "ces_topic": "hardware", "ces_urgency": "high"}
    assert cf["ces_reason"].startswith("CES 4/7")
    assert not any(c["body"].startswith(NOTE_MARKER) for c in t["comments"])   # no comment written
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


# --- OAuth client credentials -------------------------------------------------

def _oauth_api(expires_in=7200, reject_first_api_call=False, token_status=200):
    calls, state = [], {"n": 0, "rejected": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/tokens":
            body = json.loads(request.content)
            calls.append(("token", body["grant_type"], body.get("scope")))
            if token_status != 200:
                return httpx.Response(token_status, json={"error": "invalid_client",
                                                          "error_description": "Client authentication failed."})
            state["n"] += 1
            return httpx.Response(200, json={"access_token": f"tok{state['n']}", "token_type": "bearer",
                                             "expires_in": expires_in})
        calls.append(("api", request.headers.get("Authorization")))
        if reject_first_api_call and not state["rejected"]:
            state["rejected"] = True
            return httpx.Response(401, json={"error": "invalid_token"})
        return httpx.Response(200, json={"user": {"id": 1, "role": "admin"}})

    return handler, calls


def _oauth_client(handler):
    auth = OAuthClientCredentials("x", "cid", "s3cret-value")
    return RealZendesk("x", auth, transport=httpx.MockTransport(handler)), auth


def test_oauth_fetches_token_once_and_sends_bearer():
    handler, calls = _oauth_api()
    zd, auth = _oauth_client(handler)
    zd.me(); zd.me()
    assert calls == [("token", "client_credentials", "read write"), ("api", "Bearer tok1"), ("api", "Bearer tok1")]


def test_oauth_renews_on_401_once_and_retries():
    handler, calls = _oauth_api(reject_first_api_call=True)
    zd, auth = _oauth_client(handler)
    assert zd.me()["id"] == 1
    assert [c[0] for c in calls] == ["token", "api", "token", "api"] and calls[-1][1] == "Bearer tok2"


def test_oauth_renews_before_expiry(monkeypatch):
    handler, calls = _oauth_api(expires_in=120)
    zd, auth = _oauth_client(handler)
    clock = [1000.0]
    monkeypatch.setattr("ces_agent.zendesk.time.monotonic", lambda: clock[0])
    zd.me()
    clock[0] += 61                                   # past expires_in minus the 60s margin
    zd.me()
    assert auth.token_requests == 2 and calls[-1][1] == "Bearer tok2"


def test_oauth_error_reports_code_without_secrets():
    handler, _ = _oauth_api(token_status=401)
    zd, auth = _oauth_client(handler)
    with pytest.raises(ZendeskError) as e:
        zd.me()
    assert "401" in str(e.value) and "invalid_client" in str(e.value)
    assert "s3cret" not in str(e.value) and "s3cret" not in repr(auth)


def test_from_env_prefers_oauth(monkeypatch):
    for k, v in {"ZENDESK_SUBDOMAIN": "x", "ZENDESK_OAUTH_CLIENT_ID": "cid",
                 "ZENDESK_OAUTH_CLIENT_SECRET": "sec", "ZENDESK_API_TOKEN": "t", "ZENDESK_EMAIL": "a@example.com"}.items():
        monkeypatch.setenv(k, v)
    assert isinstance(RealZendesk.from_env().http.auth, OAuthClientCredentials)
    monkeypatch.delenv("ZENDESK_OAUTH_CLIENT_ID"); monkeypatch.delenv("ZENDESK_OAUTH_CLIENT_SECRET")
    assert not isinstance(RealZendesk.from_env().http.auth, OAuthClientCredentials)


def test_real_write_correction_is_one_field_only_update(real):
    zd, api = real
    zd.ensure_fields()
    api.requests.clear()
    zd.write_correction(7, 2, "billing", "low", "Two topics")
    puts = [b["ticket"] for m, p, b in api.requests if m == "PUT"]
    assert len(puts) == 1 and "comment" not in puts[0] and "assignee_id" not in puts[0]
    vals = [c["value"] for c in puts[0]["custom_fields"]]
    assert vals[:3] == [2, "ces_topic_billing", "ces_urgency_low"] and vals[3].startswith("Corrected by a reviewer")
    assert "ces_reviewed" in puts[0]["tags"] and "ces_needs_review" not in puts[0]["tags"]
    assert "ces_topic_billing" not in puts[0]["tags"]          # tagger tags come from the fields


def test_reason_field_uses_human_signal_labels():
    from ces_agent.decision import decide
    from ces_agent.zendesk import format_reason
    a = _assessment(7, ces=5)
    a.effort_signals = [{"type": "multiple_handoffs", "evidence": "1 assignee change"},
                        {"type": "follow_ups", "evidence": "2 follow-ups"}]
    text = format_reason(a, decide(5, "high", "high"))
    assert "- handoff: 1 assignee change" in text and "- follow-ups: 2 follow-ups" in text
    assert "multiple_handoffs" not in text
