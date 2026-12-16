"""Ticket -> structured CES assessment.

Consistency devices (see README, "Consistency design"):
* fixed rubric + anchors in the system prompt (ces_agent/prompt.py), versioned by hash;
* JSON schema enforced with structured outputs (`output_config.format`);
* effort_signals are produced before the score, and the score must follow from them;
* countable history facts are computed in code (ces_agent/facts.py) and given as input;
* model id, prompt version and token usage are stored with every result.

Current Claude models reject `temperature` (and forced `tool_choice`), so run-to-run variation is
not switched off by a sampling knob; it is measured instead (backtest: 3 runs per ticket).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .facts import HistoryFacts, compute_facts, parse_ts
from .pricing import cost_usd
from .prompt import OUTPUT_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT
from .zendesk import NOTE_MARKER, ZendeskClient

MAX_HISTORY_TICKETS = 6
MAX_HISTORY_CHARS = 400


@dataclass
class Assessment:
    ticket_id: int
    ces: int
    topic: str
    secondary_topic: str
    urgency: str
    effort_signals: list[dict]
    reason: str
    confidence: str
    # provenance
    scorer: str
    model: str
    prompt_version: str
    input_sha: str
    facts: dict = field(default_factory=dict)
    latency_s: float = 0.0
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    error: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


class Scorer(Protocol):
    name: str

    def score(self, ticket_id: int, run: int = 0) -> Assessment: ...


# ------------------------------------------------------------------------------ input rendering

def _fmt_ts(value: str) -> str:
    return parse_ts(value).strftime("%Y-%m-%d %H:%M UTC")


def render_ticket(zd: ZendeskClient, ticket: dict) -> tuple[str, HistoryFacts]:
    now = zd.now()
    history = zd.requester_tickets(ticket["requester_id"])
    facts = compute_facts(ticket, history, now)
    requester = zd.get_user(ticket["requester_id"])

    lines = [
        f"NOW: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"CURRENT TICKET #{ticket['id']}  channel={ticket.get('via', {}).get('channel')}  "
        f"status={ticket['status']}  created={_fmt_ts(ticket['created_at'])}",
        f"Requester: {requester['name']}",
        f"Subject: {ticket['subject']}",
        "",
        "COMPUTED HISTORY FACTS (exact, computed from ticket metadata):",
        f"- Earlier tickets from this requester in the 30 days before this ticket: {facts.recent_prior_tickets}",
        f"- Older tickets from this requester (more than 30 days before): {facts.older_tickets}",
        f"- Whole days since the earliest of these recent contacts (or this ticket): {facts.days_since_first_contact}",
        f"- Assignee changes on this ticket (after the first assignment): {facts.assignee_changes}",
        f"- Customer follow-up comments on this ticket (after the first message): {facts.customer_follow_ups}",
        f"- Hours since the last public agent reply: "
        f"{facts.hours_since_last_agent_reply if facts.hours_since_last_agent_reply is not None else 'no public agent reply yet'}",
        f"- Last public comment by: {facts.last_comment_by}",
        "",
    ]

    earlier = [t for t in history if t["id"] != ticket["id"] and t["created_at"] < ticket["created_at"]]
    earlier = earlier[-MAX_HISTORY_TICKETS:]
    lines.append(f"EARLIER TICKETS FROM THIS REQUESTER ({len(earlier)} shown, oldest first):")
    if not earlier:
        lines.append("(none)")
    for t in earlier:
        first = (t.get("description") or (t.get("comments") or [{"body": ""}])[0]["body"]).strip().replace("\n", " ")
        if len(first) > MAX_HISTORY_CHARS:
            first = first[:MAX_HISTORY_CHARS] + "..."
        lines.append(f"- #{t['id']} created {_fmt_ts(t['created_at'])}, status {t['status']}: "
                     f"\"{t['subject']}\" - customer wrote: {first}")
    lines += ["", "CONVERSATION ON THE CURRENT TICKET (oldest first):"]
    for c in sorted(ticket["comments"], key=lambda c: c["created_at"]):
        if c["body"].startswith(NOTE_MARKER):
            continue  # our own earlier assessment: never feed it back as evidence
        author = zd.get_user(c["author_id"])
        if c["author_id"] == ticket["requester_id"]:
            who = "CUSTOMER"
        elif not c.get("public", True):
            who = f"INTERNAL NOTE by {author['name']} ({author.get('team', 'agent')})"
        else:
            who = f"AGENT {author['name']} ({author.get('team', 'agent')})"
        lines.append(f"[{_fmt_ts(c['created_at'])} | {who}]\n{c['body'].strip()}\n")
    return "\n".join(lines), facts


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------ scorers

class LLMScorer:
    """Claude via the Messages API with structured outputs."""

    name = "llm"

    def __init__(self, zd: ZendeskClient, model: str | None = None, effort: str = "low",
                 record_path: Path | None = None):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic(max_retries=4)
        self.zd = zd
        self.model = model or os.environ.get("CES_MODEL") or "claude-sonnet-5-5"
        self.effort = effort
        self.record_path = record_path
        self._lock = threading.Lock()

    def score(self, ticket_id: int, run: int = 0) -> Assessment:
        ticket = self.zd.get_ticket(ticket_id)
        user_msg, facts = render_ticket(self.zd, ticket)
        input_sha = _sha(self.model, PROMPT_VERSION, user_msg)
        t0 = time.monotonic()
        base = dict(ticket_id=ticket_id, scorer=self.name, model=self.model, prompt_version=PROMPT_VERSION,
                    input_sha=input_sha, facts=facts.as_dict())
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                # Stable system prompt first so it can be served from the prompt cache.
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
                messages=[{"role": "user", "content": user_msg}],
            )
        except self.anthropic.APIStatusError as e:
            return self._record(run, Assessment(**base, ces=0, topic="", secondary_topic="", urgency="", effort_signals=[],
                              reason="", confidence="", latency_s=time.monotonic() - t0,
                              error=f"api_error {e.status_code}: {e.message}"))
        latency = time.monotonic() - t0
        u = resp.usage
        usage = {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                 "cache_read_input_tokens": u.cache_read_input_tokens or 0,
                 "cache_creation_input_tokens": u.cache_creation_input_tokens or 0}
        cost = cost_usd(self.model, usage["input_tokens"], usage["output_tokens"],
                        usage["cache_read_input_tokens"], usage["cache_creation_input_tokens"])
        common = dict(**base, latency_s=round(latency, 2), usage=usage, cost_usd=cost)
        if resp.stop_reason != "end_turn":
            # No silent fallback to another model: mixing models would undermine consistency.
            return self._record(run, Assessment(**common, ces=0, topic="", secondary_topic="", urgency="",
                                                effort_signals=[], reason="", confidence="",
                                                error=f"stop_reason={resp.stop_reason}"))
        out = json.loads(next(b.text for b in resp.content if b.type == "text"))
        a = Assessment(**common, **out)
        a.model = resp.model
        return self._record(run, a)

    def _record(self, run: int, a: Assessment) -> Assessment:
        if self.record_path:
            line = json.dumps({"run": run, **a.as_dict()}, ensure_ascii=False) + "\n"
            with self._lock, self.record_path.open("a") as fh:
                fh.write(line)
        return a


class ReplayScorer:
    """Replays recorded LLM assessments (JSONL written by LLMScorer). No API key needed."""

    name = "replay"

    def __init__(self, zd: ZendeskClient, record_path: Path):
        self.zd = zd
        self.records: dict[tuple[int, int], dict] = {}
        for line in Path(record_path).read_text().splitlines():
            r = json.loads(line)
            self.records[(r["ticket_id"], r["run"])] = r

    def score(self, ticket_id: int, run: int = 0) -> Assessment:
        r = dict(self.records[(ticket_id, run)])
        r.pop("run", None)
        return Assessment(**r)


_OUTAGE = re.compile(r"open right now|customers? (are )?(standing )?.{0,20}wait|can'?t take (any )?(card )?payments", re.I)
_CHANNEL = re.compile(r"\bphon(e|ed|ing)\b|\bcall(ed|ing)?\b|\bchat\b", re.I)
_REPEAT = re.compile(r"explain\w*\b[^.!?\n]{0,80}\b(again|several|different|every)", re.I)
_TOPIC_WORDS = {
    "billing": r"invoice|vat|charge|refund|payout|fee|subscription|cancel|debit",
    "hardware": r"terminal|card reader|printer|drawer|replacement|device",
    "onboarding": r"activat|go-live|go live|import|bank account|iban|staff|login|setup",
    "other": r"online order|webshop|feature|export|suggestion",
}


class StubScorer:
    """Deterministic keyword + facts heuristic. Offline demos and tests only; not a real scorer."""

    name = "stub"

    def __init__(self, zd: ZendeskClient):
        self.zd = zd

    def score(self, ticket_id: int, run: int = 0) -> Assessment:
        ticket = self.zd.get_ticket(ticket_id)
        user_msg, f = render_ticket(self.zd, ticket)
        text = "\n".join(c["body"] for c in ticket["comments"] if c["author_id"] == ticket["requester_id"])
        signals = []
        if f.recent_prior_tickets:
            signals.append({"type": "repeat_contact", "evidence": f"{f.recent_prior_tickets} earlier ticket(s)"})
        if f.assignee_changes >= 2:
            signals.append({"type": "multiple_handoffs", "evidence": f"{f.assignee_changes} reassignments"})
        if f.customer_follow_ups >= 2:
            signals.append({"type": "follow_ups", "evidence": f"{f.customer_follow_ups} follow-ups"})
        if f.days_since_first_contact >= 2:
            signals.append({"type": "long_resolution_time", "evidence": f"{f.days_since_first_contact} days"})
        if _CHANNEL.search(text):
            signals.append({"type": "channel_switching", "evidence": "mentions phone/chat"})
        if _REPEAT.search(text):
            signals.append({"type": "repeated_explanation", "evidence": "had to explain again"})
        outage = bool(_OUTAGE.search(text))
        if outage:
            signals.append({"type": "business_blocked_now", "evidence": "open and cannot sell"})
        points = (min(f.recent_prior_tickets, 3) + (f.assignee_changes >= 2) + (f.customer_follow_ups >= 2)
                  + (f.days_since_first_contact >= 2) + (f.days_since_first_contact >= 7)
                  + sum(s["type"] in ("channel_switching", "repeated_explanation", "business_blocked_now")
                        for s in signals))
        first = (ticket["subject"] + " " + ticket["comments"][0]["body"]).lower()
        hits = sorted(((m.start(), topic) for topic, pat in _TOPIC_WORDS.items()
                       for m in [re.search(pat, first)] if m))
        topic = hits[0][1] if hits else "other"
        urgency = "urgent" if outage else ("high" if re.search(r"payout|charged|double|declin|activat|won'?t (start|turn)", first) else
                                           ("low" if re.search(r"\?|how (do|can)|feature|export", first) else "normal"))
        return Assessment(
            ticket_id=ticket_id, ces=min(7, 1 + points), topic=topic, secondary_topic="none", urgency=urgency,
            effort_signals=signals, reason="Heuristic stub: " + (", ".join(s["type"] for s in signals) or "no signals"),
            confidence="low", scorer=self.name, model="stub", prompt_version="stub",
            input_sha=_sha("stub", user_msg), facts=f.as_dict(),
        )


def make_scorer(mode: str, zd: ZendeskClient, **kw) -> Scorer:
    if mode == "llm":
        return LLMScorer(zd, **kw)
    if mode == "stub":
        return StubScorer(zd)
    if mode == "replay":
        return ReplayScorer(zd, kw["record_path"])
    raise ValueError(mode)
