"""Run the agent on tickets: score -> decide -> write back.

    python -m ces_agent.agent score 123 456          # score these tickets now
    python -m ces_agent.agent poll --every 60        # watch for new/updated tickets (no webhook needed)

ZENDESK_MODE=fake|real selects the adapter (see .env.example).

Loop guard: a ticket is (re)scored only when its comments or its event-driven facts (handoffs,
the customer's other tickets, follow-ups) changed since the last scoring. Our own fields and tags
are ignored, and so is the passage of time, so the agent's own write never triggers another score.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from .decision import Decision, decide
from .facts import compute_facts
from .scorer import Assessment, Scorer, make_scorer
from .notify import Alert, AlertLog, Escalator, make_notifier
from .store import DecisionLog
from .zendesk import NOTE_MARKER, RealZendesk, ZendeskClient, make_zendesk


# Facts that only move when something happens on the ticket or to the customer. Time-based facts
# (days_since_first_contact, hours_since_last_agent_reply) are left out on purpose: a ticket
# getting a day older must not cause a new score and a new write.
SIGNATURE_FACTS = ("recent_prior_tickets", "older_tickets", "assignee_changes", "distinct_assignees",
                   "customer_comments", "customer_follow_ups", "agent_public_replies", "last_comment_by",
                   "channel")


def activity_signature(ticket: dict, zd: ZendeskClient) -> str:
    """Hash of the customer's comments and the event-driven facts; nothing we write ourselves.

    Our fields and tags are not part of it, and notes written by earlier versions (NOTE_MARKER)
    are skipped, so the agent's own write never triggers another score.
    """
    comments = [(c["author_id"], c["created_at"], c["public"]) for c in ticket.get("comments", [])
                if not c["body"].startswith(NOTE_MARKER)]
    facts = compute_facts(ticket, zd.requester_tickets(ticket["requester_id"]), zd.now()).as_dict()
    key = {"comments": comments, **{k: facts[k] for k in SIGNATURE_FACTS}}
    return hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:16]


class StateStore:
    """ticket id -> last activity signature (the loop guard). Scores and corrections live in SQLite `decisions`."""

    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {}

    def get(self, ticket_id: int) -> dict | None:
        return self.data.get(str(ticket_id))

    def put(self, ticket_id: int, value: dict) -> None:
        self.data[str(ticket_id)] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1))


@dataclass
class Outcome:
    ticket_id: int
    status: str  # scored | skipped | error
    assessment: Assessment | None = None
    decision: Decision | None = None
    alert: str | None = None  # sent | skipped | failed, when the decision was to escalate


def process_ticket(zd: ZendeskClient, scorer: Scorer, state: StateStore, ticket_id: int,
                   force: bool = False, escalator: Escalator | None = None,
                   decisions: DecisionLog | None = None) -> Outcome:
    ticket = zd.get_ticket(ticket_id)
    sig = activity_signature(ticket, zd)
    prev = state.get(ticket_id)
    if prev and prev["signature"] == sig and not force:
        return Outcome(ticket_id, "skipped")
    a = scorer.score(ticket_id)
    d = decide(a.ces, a.urgency, a.confidence, a.error)
    zd.write_assessment(ticket_id, a, d)
    if decisions:
        decisions.record_agent(a, d)
    alert = None
    if escalator and d.escalate and not a.error:
        alert = escalator.handle(Alert.from_assessment(a, d, zd.ticket_url(ticket_id)))
    state.put(ticket_id, {"signature": sig, "ces": a.ces, "topic": a.topic, "urgency": a.urgency,
                          "escalated": d.escalate, "needs_review": d.needs_review,
                          "prompt_version": a.prompt_version, "model": a.model,
                          "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return Outcome(ticket_id, "error" if a.error else "scored", a, d, alert)


def _print(o: Outcome, zd: ZendeskClient) -> None:
    if o.status == "skipped":
        print(f"#{o.ticket_id}: no new activity, skipped")
        return
    a, d = o.assessment, o.decision
    flags = ("ESCALATE " if d.escalate else "") + ("REVIEW " if d.needs_review else "")
    print(f"#{o.ticket_id}: CES {a.ces} {a.topic}/{a.urgency} conf={a.confidence} {flags}"
          f"${a.cost_usd:.4f} {a.latency_s:.1f}s  {zd.ticket_url(o.ticket_id)}"
          + (f"  slack:{o.alert}" if o.alert else ""))


def updated_ticket_ids(zd: ZendeskClient, since: datetime) -> list[int]:
    if isinstance(zd, RealZendesk):
        q = f"type:ticket updated>{since.strftime('%Y-%m-%dT%H:%M:%SZ')} status<solved"
        res = zd.request("GET", "/search.json", params={"query": q, "sort_by": "updated_at"})
        return [r["id"] for r in res.get("results", [])]
    return [t for t in zd.eval_ticket_ids]  # fake: everything in the dataset


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zendesk", choices=["fake", "real"], default=None, help="default: ZENDESK_MODE")
    ap.add_argument("--scorer", choices=["llm", "stub"], default="llm")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--state", type=Path, default=None)
    ap.add_argument("--notify", choices=["none", "console", "slack"], default=None,
                    help="where escalations go (default: NOTIFIER_MODE, else console)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("score")
    s1.add_argument("ids", nargs="+", type=int)
    s1.add_argument("--force", action="store_true")
    s2 = sub.add_parser("poll")
    s2.add_argument("--every", type=int, default=60)
    s2.add_argument("--once", action="store_true")
    args = ap.parse_args(argv)
    load_dotenv(".env")

    mode = args.zendesk or os.environ.get("ZENDESK_MODE", "fake")
    zd = make_zendesk("fake", state_path="data/.fake_zendesk_state.json") if mode == "fake" else make_zendesk("real")
    state = StateStore(args.state or Path(f"data/.agent_state_{mode}.json"))
    scorer = make_scorer(args.scorer, zd, **({"effort": args.effort} if args.scorer == "llm" else {}))
    zd.ensure_fields()
    mode_n = args.notify or os.environ.get("NOTIFIER_MODE", "console")
    escalator = None if mode_n == "none" else Escalator(make_notifier(mode_n), AlertLog() if mode == "real" else AlertLog("data/ces_agent_fake.sqlite3"))
    decisions = DecisionLog() if mode == "real" else DecisionLog("data/ces_agent_fake.sqlite3")

    if args.cmd == "score":
        for tid in args.ids:
            _print(process_ticket(zd, scorer, state, tid, force=args.force, escalator=escalator, decisions=decisions), zd)
        return
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    while True:
        started = datetime.now(timezone.utc)
        for tid in updated_ticket_ids(zd, since):
            _print(process_ticket(zd, scorer, state, tid, escalator=escalator, decisions=decisions), zd)
        since = started - timedelta(minutes=2)  # small overlap; the signature dedupes
        if args.once:
            return
        time.sleep(args.every)


if __name__ == "__main__":
    main()
