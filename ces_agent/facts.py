"""History facts computed in code, not by the LLM.

Anything that can be counted from ticket metadata (prior tickets, assignee changes, waiting time)
is computed here and handed to the scorer as input, so the model never has to count timestamps.
Works on Zendesk-shaped dicts (ticket + comments + audits).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

LOOKBACK_DAYS = 30


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class HistoryFacts:
    recent_prior_tickets: int          # same requester, created within LOOKBACK_DAYS before this ticket
    older_tickets: int                 # same requester, older than the lookback window
    assignee_changes: int              # reassignments after the first assignment
    distinct_assignees: int
    customer_comments: int             # public comments by the requester on this ticket
    customer_follow_ups: int           # customer comments after the first one
    agent_public_replies: int
    days_since_first_contact: int      # from the earliest recent ticket (or this one) to now
    hours_since_last_agent_reply: float | None  # None if no agent has replied publicly
    last_comment_by: str               # "customer" | "agent"
    channel: str
    recent_prior_subjects: tuple[str, ...]

    def as_dict(self) -> dict:
        return asdict(self)


NOTE_MARKER = "[CES agent]"  # first characters of every internal note the agent writes
_ROUTING = ("assignee_id", "group_id")


def _routing_changes(audit: dict) -> dict:
    return {ev["field_name"]: (str(ev.get("previous_value")), str(ev.get("value")))
            for ev in audit.get("events", []) if ev.get("field_name") in _ROUTING}


def _is_own_write(audit: dict) -> bool:
    """Our write: marked by the adapter (it changed a CES field) or, for older runs, held our note."""
    return audit.get("ces_agent_write", False) or any(ev.get("type") == "Comment" and str(ev.get("body", "")).startswith(NOTE_MARKER)
               for ev in audit.get("events", []))


def _assignee_changes(ticket: dict) -> tuple[int, int]:
    """Reassignments after the first assignment.

    One audit counts once if it moved the ticket to another agent OR another group (a team
    handoff in Zendesk is often a group change). Setting an assignee or group for the first
    time (from empty) is routing, not a handoff.

    The agent's own writes are not handoffs. Zendesk auto-assigns an unassigned ticket to the
    agent who comments on it, so the audit holding our note can carry an assignee/group change,
    and the update that puts the ticket back undoes it. Both are skipped.
    """
    changes = 0
    assignees: set = set()
    own_routing: dict | None = None
    for audit in ticket.get("audits", []):
        routing = _routing_changes(audit)
        if _is_own_write(audit):
            if routing:  # a later write on an already auto-assigned ticket changes nothing
                own_routing = routing
            continue
        if own_routing and routing and all(
                f in own_routing and own_routing[f] == (new, prev) for f, (prev, new) in routing.items()):
            own_routing = None  # the restore that follows our write
            continue
        own_routing = None
        moved = False
        for ev in audit.get("events", []):
            if ev.get("field_name") not in _ROUTING:
                continue
            prev, new = ev.get("previous_value"), ev.get("value")
            if ev["field_name"] == "assignee_id" and new not in (None, ""):
                assignees.add(str(new))
            if prev not in (None, "") and new not in (None, "") and str(prev) != str(new):
                moved = True
        changes += moved
    if not assignees and ticket.get("assignee_id") is not None:
        assignees.add(str(ticket["assignee_id"]))
    return changes, len(assignees)


def compute_facts(ticket: dict, requester_tickets: list[dict], now: datetime,
                  lookback_days: int = LOOKBACK_DAYS) -> HistoryFacts:
    """`requester_tickets` may include `ticket` itself; it is skipped."""
    created = parse_ts(ticket["created_at"])
    window_start = created - timedelta(days=lookback_days)

    recent, older = [], 0
    for t in requester_tickets:
        if t["id"] == ticket["id"]:
            continue
        t_created = parse_ts(t["created_at"])
        if t_created >= created:
            continue
        if t_created >= window_start:
            recent.append(t)
        else:
            older += 1
    recent.sort(key=lambda t: t["created_at"])

    first_contact = min([created] + [parse_ts(t["created_at"]) for t in recent])
    requester_id = ticket["requester_id"]
    public = [c for c in ticket.get("comments", []) if c.get("public", True)]
    customer = [c for c in public if c["author_id"] == requester_id]
    agent = [c for c in public if c["author_id"] != requester_id]

    last_agent = max((parse_ts(c["created_at"]) for c in agent), default=None)
    changes, distinct = _assignee_changes(ticket)
    last_by = "customer"
    if public:
        last = max(public, key=lambda c: c["created_at"])
        last_by = "customer" if last["author_id"] == requester_id else "agent"

    return HistoryFacts(
        recent_prior_tickets=len(recent),
        older_tickets=older,
        assignee_changes=changes,
        distinct_assignees=distinct,
        customer_comments=len(customer),
        customer_follow_ups=max(0, len(customer) - 1),
        agent_public_replies=len(agent),
        days_since_first_contact=int((now - first_contact).total_seconds() // 86400),
        hours_since_last_agent_reply=(
            round((now - last_agent).total_seconds() / 3600, 1) if last_agent else None
        ),
        last_comment_by=last_by,
        channel=ticket.get("via", {}).get("channel", "unknown"),
        recent_prior_subjects=tuple(t["subject"] for t in recent),
    )
