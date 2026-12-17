"""SQLite `decisions` table: every score the agent wrote and every correction a person made.

One row per event, never updated in place, so the history of a ticket can be replayed:
    source = "agent"   the model's assessment that was written to Zendesk
    source = "human"   a correction from the review page (previous_* hold what it replaced)

The latest row per ticket is the ticket's current CES as far as the agent knows.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("data/ces_agent.sqlite3")  # shared with the `alerts` table (ces_agent/notify.py)

SCHEMA = """CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    source TEXT NOT NULL,            -- agent | human
    ces INTEGER,
    topic TEXT,
    urgency TEXT,
    needs_review INTEGER NOT NULL DEFAULT 0,
    escalated INTEGER NOT NULL DEFAULT 0,
    reason TEXT,                     -- model reason (agent) or the reviewer's note (human)
    previous_ces INTEGER,
    previous_topic TEXT,
    previous_urgency TEXT,
    reviewer TEXT,
    model TEXT,
    prompt_version TEXT,
    created_at TEXT NOT NULL)"""

COLUMNS = ["id", "ticket_id", "source", "ces", "topic", "urgency", "needs_review", "escalated", "reason",
           "previous_ces", "previous_topic", "previous_urgency", "reviewer", "model", "prompt_version", "created_at"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DecisionLog:
    def __init__(self, path: str | Path = DB_PATH):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute(SCHEMA)
        self.db.commit()

    def _insert(self, **row) -> int:
        row.setdefault("created_at", _now())
        cols = ", ".join(row)
        cur = self.db.execute(f"INSERT INTO decisions ({cols}) VALUES ({', '.join('?' * len(row))})",
                              tuple(row.values()))
        self.db.commit()
        return cur.lastrowid

    def record_agent(self, a, d, created_at: str | None = None) -> int:
        return self._insert(ticket_id=a.ticket_id, source="agent", ces=None if a.error else a.ces,
                            topic=None if a.error else a.topic, urgency=None if a.error else a.urgency,
                            needs_review=int(d.needs_review), escalated=int(d.escalate),
                            reason=a.error or a.reason, model=a.model, prompt_version=a.prompt_version,
                            **({"created_at": created_at} if created_at else {}))

    def record_correction(self, ticket_id: int, ces: int, topic: str, urgency: str, note: str,
                          previous: dict | None, reviewer: str = "") -> int:
        previous = previous or {}
        return self._insert(ticket_id=ticket_id, source="human", ces=ces, topic=topic, urgency=urgency,
                            needs_review=0, escalated=int(previous.get("escalated") or 0), reason=note,
                            previous_ces=previous.get("ces"), previous_topic=previous.get("topic"),
                            previous_urgency=previous.get("urgency"), reviewer=reviewer)

    def latest(self, ticket_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM decisions WHERE ticket_id=? ORDER BY id DESC LIMIT 1", (ticket_id,)).fetchone()
        return dict(r) if r else None

    def current(self, limit: int = 200) -> list[dict]:
        """Latest row per ticket, most recently changed first."""
        rows = self.db.execute(
            "SELECT d.* FROM decisions d JOIN (SELECT ticket_id, MAX(id) AS id FROM decisions GROUP BY ticket_id) m"
            " ON d.id = m.id ORDER BY d.id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def history(self, ticket_id: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM decisions WHERE ticket_id=? ORDER BY id", (ticket_id,)).fetchall()]

    def corrections_csv(self) -> str:
        out = io.StringIO()
        w = csv.writer(out)
        cols = ["created_at", "ticket_id", "previous_ces", "ces", "previous_topic", "topic", "previous_urgency",
                "urgency", "reason", "reviewer"]
        w.writerow([c if c != "reason" else "note" for c in cols])
        for r in self.db.execute(f"SELECT {', '.join(cols)} FROM decisions WHERE source='human' ORDER BY id"):
            w.writerow(list(r))
        return out.getvalue()

    def is_empty(self) -> bool:
        return self.db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 0
