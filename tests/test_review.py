"""Review page: list, correction -> Zendesk fields + decisions row, CSV export."""

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from ces_agent.agent import StateStore, process_ticket
from ces_agent.review import create_app
from ces_agent.scorer import StubScorer
from ces_agent.store import DecisionLog
from ces_agent.zendesk import REVIEW_TAG, REVIEWED_TAG, FakeZendesk

ROOT = Path(__file__).resolve().parents[1]


def _setup(tmp_path):
    zd = FakeZendesk(ROOT / "data/template/tickets.json")
    log = DecisionLog(tmp_path / "d.sqlite3")
    state = StateStore(tmp_path / "s.json")
    for tid in zd.eval_ticket_ids[:12]:
        process_ticket(zd, StubScorer(zd), state, tid, decisions=log)
    return zd, log, TestClient(create_app(zd, log))


def test_list_shows_latest_decisions_review_first(tmp_path):
    zd, log, client = _setup(tmp_path)
    html = client.get("/").text
    assert "12 tickets" in html and "Export corrections (CSV)" in html
    pos = {r["ticket_id"]: html.index(f"#{r['ticket_id']}<") for r in log.current()}
    review = [pos[r["ticket_id"]] for r in log.current() if r["needs_review"]]
    rest = [pos[r["ticket_id"]] for r in log.current() if not r["needs_review"]]
    assert not (review and rest) or max(review) < min(rest)


def test_review_queue_is_sorted_first():
    from ces_agent.review import render_page
    rows = [{"id": i, "ticket_id": t, "ces": 3, "topic": "other", "urgency": "low", "needs_review": nr,
             "escalated": 0, "source": "agent", "reason": ""} for i, (t, nr) in enumerate([(11, 0), (12, 1), (13, 0)])]
    html = render_page(rows, lambda t: f"https://x/{t}")
    assert html.index("#12<") < html.index("#13<") < html.index("#11<")


def test_correction_updates_zendesk_logs_and_exports(tmp_path):
    zd, log, client = _setup(tmp_path)
    tid = log.current()[0]["ticket_id"]
    before = log.latest(tid)
    r = client.post(f"/tickets/{tid}/correct", data={"ces": "2", "topic": "billing", "urgency": "low",
                                                     "note": "Two topics, not repeat effort", "reviewer": "Lead"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/?ok={tid}"
    t = zd.get_ticket(tid)
    cf = {c["id"]: c["value"] for c in t["custom_fields"]}
    assert (cf["ces_score"], cf["ces_topic"], cf["ces_urgency"]) == (2, "billing", "low")
    assert cf["ces_reason"].startswith("Corrected by a reviewer") and "Two topics" in cf["ces_reason"]
    assert "--- Agent's assessment ---" in cf["ces_reason"]
    assert REVIEWED_TAG in t["tags"] and REVIEW_TAG not in t["tags"]
    row = log.latest(tid)
    assert (row["source"], row["ces"], row["previous_ces"], row["reviewer"]) == ("human", 2, before["ces"], "Lead")
    rows = list(csv.DictReader(io.StringIO(client.get("/corrections.csv").text)))
    assert len(rows) == 1 and rows[0]["ticket_id"] == str(tid) and rows[0]["note"] == "Two topics, not repeat effort"
    # a second correction keeps the agent's text once, not nested
    client.post(f"/tickets/{tid}/correct", data={"ces": "3", "topic": "billing", "urgency": "low", "note": "again"})
    reason = {c["id"]: c["value"] for c in zd.get_ticket(tid)["custom_fields"]}["ces_reason"]
    assert reason.count("--- Agent's assessment ---") == 1 and "CES 2 -> 3" in reason
    assert "corrected" in client.get("/").text


def test_invalid_correction_is_rejected(tmp_path):
    zd, log, client = _setup(tmp_path)
    tid = log.current()[0]["ticket_id"]
    for bad in ({"ces": "9", "topic": "billing", "urgency": "low", "note": "xyz"},
                {"ces": "3", "topic": "sales", "urgency": "low", "note": "xyz"},
                {"ces": "3", "topic": "billing", "urgency": "low", "note": " "}):
        assert client.post(f"/tickets/{tid}/correct", data=bad).status_code == 422
    assert client.post("/tickets/999999/correct", data={"ces": "3", "topic": "billing", "urgency": "low",
                                                         "note": "xyz"}).status_code == 404
    assert log.corrections_csv().count("\n") == 1                     # header only


def test_html_escapes_text(tmp_path):
    from ces_agent.review import render_page
    html = render_page([{"id": 1, "ticket_id": 5, "ces": 3, "topic": "other", "urgency": "low", "needs_review": 0,
                         "escalated": 0, "source": "agent", "reason": "<script>alert(1)</script>"}],
                       lambda t: f"https://x/{t}")
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_reason_is_shown_in_full_with_hover_text():
    from ces_agent.review import render_page
    long = "First ticket on this problem, but the customer was transferred once to Onboarding " * 3
    html = render_page([{"id": 1, "ticket_id": 5, "ces": 3, "topic": "other", "urgency": "low", "needs_review": 0,
                         "escalated": 0, "source": "agent", "reason": long}], lambda t: f"https://x/{t}")
    assert html.count(long.strip()) == 2                        # visible text + title tooltip, not cut mid-word
