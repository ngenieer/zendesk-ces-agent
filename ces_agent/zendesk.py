"""Zendesk adapters.

`ZendeskClient` is the interface the rest of the app uses. `FakeZendesk` reads a local JSON file
shaped like Zendesk API objects (tickets with comments and audits, users). `RealZendesk` (REST API)
is added in a later stage.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Protocol


class ZendeskClient(Protocol):
    def get_ticket(self, ticket_id: int) -> dict: ...
    def requester_tickets(self, requester_id: int) -> list[dict]: ...
    def get_user(self, user_id: int) -> dict: ...
    def now(self) -> datetime: ...


class FakeZendesk:
    """JSON-file backed Zendesk. `reference_time` in the file acts as "now" so results are reproducible."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        doc = json.loads(self.path.read_text())
        self.doc = doc
        self._tickets = {t["id"]: t for t in doc["tickets"]}
        self._users = {u["id"]: u for u in doc["users"]}
        self._now = datetime.fromisoformat(doc["reference_time"])
        self.eval_ticket_ids: list[int] = doc.get("eval_ticket_ids", [])

    def get_ticket(self, ticket_id: int) -> dict:
        return self._tickets[ticket_id]

    def requester_tickets(self, requester_id: int) -> list[dict]:
        return sorted((t for t in self._tickets.values() if t["requester_id"] == requester_id),
                      key=lambda t: t["created_at"])

    def get_user(self, user_id: int) -> dict:
        return self._users[user_id]

    def now(self) -> datetime:
        return self._now
