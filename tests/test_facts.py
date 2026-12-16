from datetime import datetime, timezone

from ces_agent.facts import compute_facts

NOW = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)
CUST, A1, A2, A3 = 1, 10, 11, 12


def _t(tid, created, subject="s", comments=(), audits=()):
    return {"id": tid, "requester_id": CUST, "subject": subject, "created_at": created,
            "via": {"channel": "email"}, "comments": list(comments), "audits": list(audits)}


def _c(author, at, public=True):
    return {"author_id": author, "created_at": at, "public": public, "body": "x"}


def _assign(prev, new):
    return {"events": [{"field_name": "assignee_id", "previous_value": prev, "value": new}]}


def test_history_facts():
    current = _t(
        100, "2026-11-30T09:00:00Z",
        comments=[_c(CUST, "2026-11-30T09:00:00Z"), _c(A1, "2026-11-30T10:00:00Z"),
                  _c(A1, "2026-11-30T10:05:00Z", public=False), _c(CUST, "2026-11-30T15:00:00Z"),
                  _c(A2, "2026-12-01T08:00:00Z"), _c(CUST, "2026-12-01T11:00:00Z")],
        audits=[_assign(None, A1), _assign(A1, A2), _assign(A2, A3)],
    )
    history = [
        _t(90, "2026-11-24T12:00:00Z", "first time"),   # recent -> counts; first contact
        _t(95, "2026-11-28T12:00:00Z", "second time"),  # recent
        _t(10, "2026-08-01T12:00:00Z", "unrelated"),    # older than 30 days
        _t(200, "2026-12-01T12:00:00Z", "later"),       # created after current -> ignored
        current,
    ]
    f = compute_facts(current, history, NOW)
    assert f.recent_prior_tickets == 2
    assert f.older_tickets == 1
    assert f.assignee_changes == 2           # initial assignment is not a handoff
    assert f.distinct_assignees == 3
    assert f.customer_comments == 3 and f.customer_follow_ups == 2
    assert f.agent_public_replies == 2       # internal note excluded
    assert f.days_since_first_contact == 7   # from 2026-11-24 12:00 to 2026-12-01 13:00
    assert f.hours_since_last_agent_reply == 5.0
    assert f.last_comment_by == "customer"
    assert f.recent_prior_subjects == ("first time", "second time")


def test_no_history_no_agent():
    t = _t(1, "2026-12-01T10:00:00Z", comments=[_c(CUST, "2026-12-01T10:00:00Z")])
    f = compute_facts(t, [t], NOW)
    assert (f.recent_prior_tickets, f.assignee_changes, f.customer_follow_ups, f.days_since_first_contact) == (0, 0, 0, 0)
    assert f.hours_since_last_agent_reply is None
