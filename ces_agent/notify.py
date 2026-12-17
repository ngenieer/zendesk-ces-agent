"""Slack escalation through Incoming Webhooks, one webhook per channel.

Routing (topic -> .env key):
    billing    -> SLACK_WEBHOOK_BILLING
    hardware   -> SLACK_WEBHOOK_HARDWARE
    onboarding -> SLACK_WEBHOOK_ONBOARDING
    other      -> SLACK_WEBHOOK_DEFAULT, or SLACK_WEBHOOK_ONBOARDING if that is not set
    (only "other" falls back; a missing billing/hardware/onboarding webhook fails loudly)

Webhook URLs are secrets: they are never printed or logged. Errors name the .env key, not the URL.

Dedupe: a ticket is posted the first time it is escalated, and again only if its score goes UP.
A re-score at the same or a lower score stays quiet. Every attempt (sent, skipped, failed) is
recorded in SQLite (`alerts` table), so the history can be audited.

Privacy: the message carries the score, topic, urgency, the model's one-line reason, a few
effort signals and the ticket link. It never carries the requester's name or email. Email
addresses and phone numbers are masked in any free text as a safety net.

    python -m ces_agent.notify send 8 --zendesk real            # post one ticket's alert (reads Zendesk only)
    python -m ces_agent.notify send 8 --zendesk real --dry-run  # show routing + message, post nothing
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

WEBHOOK_KEYS = {"billing": "SLACK_WEBHOOK_BILLING", "hardware": "SLACK_WEBHOOK_HARDWARE",
                "onboarding": "SLACK_WEBHOOK_ONBOARDING", "other": "SLACK_WEBHOOK_DEFAULT"}
FALLBACK_KEY = "SLACK_WEBHOOK_ONBOARDING"
DB_PATH = Path("data/ces_agent.sqlite3")
MAX_SIGNALS = 3

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# international (+32 470 12 34 56) or local Belgian style (0470 12 34 56, 02/123.45.67);
# ISO dates and ticket numbers must not match
_PHONE = re.compile(r"\+\d{1,3}(?:[ ./()-]?\d{1,4}){3,6}|\b0\d{1,3}(?:[ ./]\d{2,3}){2,4}\b")


class NotifyError(RuntimeError):
    pass


def scrub(text: str) -> str:
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text or ""))


@dataclass
class Alert:
    ticket_id: int
    ces: int
    topic: str
    urgency: str
    reason: str
    signals: list[dict] = field(default_factory=list)  # [{"type": ..., "evidence": ...}]
    needs_review: bool = False
    ticket_url: str = ""
    confidence: str = ""

    @classmethod
    def from_assessment(cls, a, d, ticket_url: str) -> "Alert":
        return cls(a.ticket_id, a.ces, a.topic, a.urgency, a.reason, list(a.effort_signals),
                   d.needs_review, ticket_url, a.confidence)


# ------------------------------------------------------------------------------------- routing

def route(topic: str, env: dict | None = None) -> str:
    """Return the .env key whose webhook receives this topic.

    Only the default channel falls back (to onboarding). A missing billing or hardware webhook is
    an error at send time, not a silent post to the wrong team.
    """
    env = os.environ if env is None else env
    key = WEBHOOK_KEYS.get(topic, "SLACK_WEBHOOK_DEFAULT")
    if key == "SLACK_WEBHOOK_DEFAULT" and not env.get(key):
        return FALLBACK_KEY
    return key


# ------------------------------------------------------------------------------------- message

def _one_line(text: str, limit: int = 220) -> str:
    text = " ".join(scrub(text).split())
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return first if len(first) <= limit else first[: limit - 1].rstrip() + "…"


# Display labels for the signal types (ces_agent/prompt.py). Count-bearing labels take the
# singular when the evidence starts with "1 ..." (e.g. "1 assignee change" -> "handoff").
_LABELS = {"multiple_handoffs": ("handoff", "handoffs"), "follow_ups": ("follow-up", "follow-ups"),
           "repeat_contact": ("repeat contact", "repeat contact"),
           "long_resolution_time": ("long resolution time", "long resolution time"),
           "channel_switching": ("channel switching", "channel switching"),
           "repeated_explanation": ("repeated explanation", "repeated explanation")}


def signal_label(sig_type: str, evidence: str) -> str:
    one, many = _LABELS.get(sig_type, (sig_type.replace("_", " "),) * 2)
    m = re.match(r"\s*(\d+)\b", evidence or "")
    return one if m and int(m[1]) == 1 else many


def build_message(alert: Alert) -> dict:
    """Block Kit payload. `text` is the notification / fallback line."""
    review = " · :warning: *Needs review*" if alert.needs_review else ""
    head = f"CES {alert.ces}/7 · {alert.topic} · urgency {alert.urgency}"
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"High-effort ticket #{alert.ticket_id}"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{head}*{review}\n{_one_line(alert.reason)}"
                                     + (f"\nZendesk: {alert.ticket_url}" if alert.ticket_url else "")}},
    ]
    sig = [f"• *{signal_label(s['type'], s.get('evidence', ''))}*: {_one_line(s.get('evidence', ''), 140)}"
           for s in alert.signals[:MAX_SIGNALS]]
    if sig:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "*Effort signals*\n" + "\n".join(sig)}})
    if alert.needs_review:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       "Score is in the 4-5 band where runs disagree most. Please confirm before acting."}]})
    if alert.ticket_url:
        blocks.append({"type": "actions", "elements": [{"type": "button", "text": {"type": "plain_text",
                       "text": "Open in Zendesk"}, "url": alert.ticket_url}]})
    return {"text": f"High-effort ticket #{alert.ticket_id}: {head}" + (" (needs review)" if alert.needs_review else "")
                    + (f" {alert.ticket_url}" if alert.ticket_url else ""),
            "blocks": blocks}


# ------------------------------------------------------------------------------------- senders

class SlackWebhookNotifier:
    name = "slack"

    def __init__(self, env: dict | None = None, transport=None):
        self.env = os.environ if env is None else env
        self.http = httpx.Client(timeout=15, transport=transport)

    def send(self, key: str, payload: dict) -> None:
        url = self.env.get(key)
        if not url:
            raise NotifyError(f"{key} is not set")
        for attempt in range(4):
            try:
                r = self.http.post(url, json=payload)
            except httpx.HTTPError as e:  # the message may contain the URL: report the type only
                raise NotifyError(f"{key}: {type(e).__name__}") from None
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(30, float(r.headers.get("Retry-After", 2 ** attempt))))
                continue
            if r.status_code != 200:
                raise NotifyError(f"{key} -> {r.status_code}: {r.text[:100]}")
            return
        raise NotifyError(f"{key}: gave up after retries")


class ConsoleNotifier:
    name = "console"

    def send(self, key: str, payload: dict) -> None:
        print(f"[slack:{key}] {payload['text']}")


def make_notifier(mode: str | None = None):
    mode = mode or os.environ.get("NOTIFIER_MODE", "console")
    return SlackWebhookNotifier() if mode == "slack" else ConsoleNotifier()


# ------------------------------------------------------------------------------------- dedupe log

class AlertLog:
    """SQLite record of every alert attempt."""

    SCHEMA = """CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        ces INTEGER NOT NULL,
        topic TEXT NOT NULL,
        urgency TEXT NOT NULL,
        needs_review INTEGER NOT NULL,
        webhook_key TEXT,
        status TEXT NOT NULL,           -- sent | skipped | failed
        detail TEXT,
        created_at TEXT NOT NULL)"""

    def __init__(self, path: str | Path = DB_PATH):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.execute(self.SCHEMA)
        self.db.commit()

    def last_sent_ces(self, ticket_id: int) -> int | None:
        row = self.db.execute("SELECT MAX(ces) FROM alerts WHERE ticket_id=? AND status='sent'", (ticket_id,)).fetchone()
        return row[0]

    def record(self, alert: Alert, key: str | None, status: str, detail: str = "") -> None:
        self.db.execute("INSERT INTO alerts (ticket_id, ces, topic, urgency, needs_review, webhook_key, status,"
                        " detail, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (alert.ticket_id, alert.ces, alert.topic, alert.urgency, int(alert.needs_review), key,
                         status, detail, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        self.db.commit()

    def rows(self, ticket_id: int | None = None) -> list[tuple]:
        q, p = "SELECT ticket_id, ces, webhook_key, status, detail FROM alerts", ()
        if ticket_id is not None:
            q, p = q + " WHERE ticket_id=?", (ticket_id,)
        return self.db.execute(q + " ORDER BY id", p).fetchall()


class Escalator:
    def __init__(self, notifier, log: AlertLog, env: dict | None = None):
        self.notifier, self.log = notifier, log
        self.env = os.environ if env is None else env

    def handle(self, alert: Alert) -> str:
        """Post if this is the first alert for the ticket or the score went up. Returns the status."""
        prev = self.log.last_sent_ces(alert.ticket_id)
        if prev is not None and alert.ces <= prev:
            self.log.record(alert, None, "skipped", f"already alerted at CES {prev}")
            return "skipped"
        key = route(alert.topic, self.env)
        try:
            self.notifier.send(key, build_message(alert))
        except NotifyError as e:
            self.log.record(alert, key, "failed", str(e))
            return "failed"
        self.log.record(alert, key, "sent", "first alert" if prev is None else f"score up from {prev}")
        return "sent"


# ------------------------------------------------------------------------------------- backfill

def parse_reason_field(text: str) -> tuple[str, list[dict]]:
    """Read back the reason and effort signals from the "CES reason" field (see format_reason)."""
    reason, signals, in_signals = "", [], False
    for line in (text or "").splitlines():
        if line.startswith("Why: "):
            reason = line[5:].strip()
        elif line.startswith("Effort signals:"):
            in_signals = True
        elif in_signals and line.startswith("- ") and ": " in line:
            t, ev = line[2:].split(": ", 1)
            signals.append({"type": t.strip(), "evidence": ev.strip()})
        elif in_signals and not line.strip():
            in_signals = False
    return reason, signals


def alert_from_zendesk(zd, ticket_id: int):
    """(Alert, Decision) rebuilt from the ticket's CES fields. Read-only."""
    from .decision import decide

    ids = zd.ensure_fields()
    t = zd.request("GET", f"/tickets/{ticket_id}.json")["ticket"]
    cf = {c["id"]: c["value"] for c in t["custom_fields"]}
    if cf.get(ids["ces_score"]) is None:
        raise NotifyError(f"ticket {ticket_id} has no CES score yet")
    ces = int(cf[ids["ces_score"]])
    topic = (cf.get(ids["ces_topic"]) or "ces_topic_other").removeprefix("ces_topic_")
    urgency = (cf.get(ids["ces_urgency"]) or "ces_urgency_normal").removeprefix("ces_urgency_")
    text = cf.get(ids["ces_reason"]) or ""
    conf = (re.search(r"confidence (\w+)", text) or [None, "medium"])[1]
    reason, signals = parse_reason_field(text)
    d = decide(ces, urgency, conf)
    return Alert(ticket_id, ces, topic, urgency, reason, signals, d.needs_review, zd.ticket_url(ticket_id), conf), d


def main(argv: list[str] | None = None) -> None:
    from dotenv import load_dotenv

    from .zendesk import make_zendesk

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["send"])
    ap.add_argument("ids", nargs="+", type=int)
    ap.add_argument("--zendesk", choices=["real"], default="real")
    ap.add_argument("--dry-run", action="store_true", help="print routing and payload, post nothing")
    ap.add_argument("--notify", choices=["slack", "console"], default="slack")
    args = ap.parse_args(argv)
    load_dotenv(".env")
    zd = make_zendesk(args.zendesk)
    esc = Escalator(make_notifier(args.notify), AlertLog())
    for tid in args.ids:
        alert, d = alert_from_zendesk(zd, tid)
        if not d.escalate:
            print(f"#{tid}: CES {alert.ces}/{alert.urgency}: not an escalation, nothing to send")
            continue
        if args.dry_run:
            print(f"#{tid} -> {route(alert.topic)} (set: {bool(os.environ.get(route(alert.topic)))})")
            print(json.dumps(build_message(alert), indent=1, ensure_ascii=False))
            continue
        print(f"#{tid}: {esc.handle(alert)} -> {route(alert.topic)}")


if __name__ == "__main__":
    main()
