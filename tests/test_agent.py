"""The agent writes once per new activity and never re-scores because of its own write."""

from pathlib import Path

from ces_agent.agent import StateStore, process_ticket
from ces_agent.scorer import StubScorer
from ces_agent.zendesk import FakeZendesk

ROOT = Path(__file__).resolve().parents[1]


def test_own_write_does_not_trigger_rescore(tmp_path):
    zd = FakeZendesk(ROOT / "data/template/tickets.json")
    state = StateStore(tmp_path / "state.json")
    scorer = StubScorer(zd)
    tid = zd.eval_ticket_ids[3]

    first = process_ticket(zd, scorer, state, tid)
    assert first.status == "scored"
    n_comments = len(zd.get_ticket(tid)["comments"])

    again = process_ticket(zd, scorer, state, tid)      # only our note/fields/tags changed
    assert again.status == "skipped"
    assert len(zd.get_ticket(tid)["comments"]) == n_comments            # the write adds no comment

    t = zd.get_ticket(tid)                               # the customer writes again
    t["comments"].append({"id": 1, "author_id": t["requester_id"], "public": True, "body": "Any news?",
                          "created_at": "2026-12-01T12:59:00Z"})
    assert process_ticket(zd, scorer, state, tid).status == "scored"


def test_scorer_never_sees_its_own_notes(tmp_path):
    from ces_agent.scorer import render_ticket

    zd = FakeZendesk(ROOT / "data/template/tickets.json")
    tid = zd.eval_ticket_ids[0]
    before, _ = render_ticket(zd, zd.get_ticket(tid))
    process_ticket(zd, StubScorer(zd), StateStore(tmp_path / "s.json"), tid)
    after, _ = render_ticket(zd, zd.get_ticket(tid))
    assert before == after


def test_time_passing_alone_does_not_rescore(tmp_path):
    from datetime import timedelta

    zd = FakeZendesk(ROOT / "data/template/tickets.json")
    state = StateStore(tmp_path / "state.json")
    tid = zd.eval_ticket_ids[5]
    assert process_ticket(zd, StubScorer(zd), state, tid).status == "scored"
    zd._now += timedelta(days=3)                       # days_since_first_contact etc. move on
    assert process_ticket(zd, StubScorer(zd), state, tid).status == "skipped"


def test_new_handoff_rescores(tmp_path):
    zd = FakeZendesk(ROOT / "data/template/tickets.json")
    state = StateStore(tmp_path / "state.json")
    tid = zd.eval_ticket_ids[5]
    process_ticket(zd, StubScorer(zd), state, tid)
    t = zd.get_ticket(tid)
    t["audits"].append({"created_at": "2026-12-01T12:58:00Z", "events": [
        {"type": "Change", "field_name": "assignee_id", "previous_value": "901", "value": "902"}]})
    assert process_ticket(zd, StubScorer(zd), state, tid).status == "scored"
