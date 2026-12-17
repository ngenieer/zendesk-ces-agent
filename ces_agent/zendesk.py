"""Zendesk adapters.

`ZendeskClient` is the interface the rest of the app uses. Both adapters return Zendesk-shaped
dicts: a ticket with its "comments" and "audits" merged in, so the scorer and the fact code
(ces_agent/facts.py) never know which one they talk to.

* FakeZendesk - JSON file (the synthetic dataset). Writes go to a separate state file.
* RealZendesk - REST API v2. Default auth: OAuth client credentials (ZENDESK_OAUTH_CLIENT_ID /
  ZENDESK_OAUTH_CLIENT_SECRET); an email + API token pair is accepted as an alternative.

Write contract:
  ensure_fields()                  -> {"ces_score": id, "ces_topic": id, "ces_urgency": id}
  write_assessment(id, a, d)       ONE ticket update: custom fields (score, topic, urgency,
                                   reason) + tags, so a single audit holds the whole decision.
                                   No comment is written (see README, "Why a field, not a note").

Loop guard: our own update is itself a "ticket updated" event. The agent compares an activity
signature that ignores our fields and tags (and notes written by earlier versions) (ces_agent/agent.py), so it never re-scores
because of its own write.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import httpx

from .facts import NOTE_MARKER
from .labels import signal_label  # re-exported: the scorer and agent import it from here

if TYPE_CHECKING:
    from .decision import Decision
    from .scorer import Assessment

FIELD_TITLES = {"ces_score": "CES score", "ces_topic": "CES topic", "ces_urgency": "CES urgency",
                "ces_reason": "CES reason"}
TOPIC_VALUES = ["billing", "hardware", "onboarding", "other"]
URGENCY_VALUES = ["low", "normal", "high", "urgent"]
REVIEW_TAG = "ces_needs_review"
ESCALATED_TAG = "ces_escalated"


class ZendeskClient(Protocol):
    def get_ticket(self, ticket_id: int) -> dict: ...
    def requester_tickets(self, requester_id: int) -> list[dict]: ...
    def get_user(self, user_id: int) -> dict: ...
    def now(self) -> datetime: ...
    def ensure_fields(self) -> dict[str, int | str]: ...
    def write_assessment(self, ticket_id: int, a: "Assessment", d: "Decision") -> None: ...
    def write_correction(self, ticket_id: int, ces: int, topic: str, urgency: str, note: str) -> None: ...
    def ticket_url(self, ticket_id: int) -> str: ...


REVIEWED_TAG = "ces_reviewed"
_AGENT_HEADER = "--- Agent's assessment ---"


def format_correction(previous_text: str, old: dict, ces: int, topic: str, urgency: str, note: str) -> str:
    """Reason-field text after a person corrects the score. The agent's own text is kept below."""
    agent_text = (previous_text or "").split(_AGENT_HEADER + "\n", 1)[-1]  # don't nest earlier corrections
    def arrow(k, new):
        return f"{old.get(k)} -> {new}" if old.get(k) not in (None, new) else f"{new}"
    head = (f"Corrected by a reviewer on {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC: CES {arrow('ces', ces)}, "
            f"topic {arrow('topic', topic)}, urgency {arrow('urgency', urgency)}.")
    return f"{head}\nNote: {note.strip()}\n\n{_AGENT_HEADER}\n{agent_text}"


def format_reason(a: "Assessment", d: "Decision") -> str:
    """Text for the "CES reason" field (multi-line, agents only)."""
    if a.error:
        return (f"Scoring failed: {a.error}. The score fields keep their previous values. "
                f"Please assess this ticket manually. (model {a.model}, prompt {a.prompt_version})")
    lines = [f"CES {a.ces}/7 · {a.topic}"
             + (f" (+{a.secondary_topic})" if a.secondary_topic not in ("", "none") else "")
             + f" · urgency {a.urgency} · confidence {a.confidence}",
             "", f"Why: {a.reason}", ""]
    if a.effort_signals:
        lines.append("Effort signals:")
        lines += [f"- {signal_label(s['type'], s['evidence'])}: {s['evidence']}" for s in a.effort_signals]
        lines.append("")
    action = "Escalated to Slack" if d.escalate else "Not escalated"
    if d.needs_review:
        action += " · NEEDS REVIEW"
    lines.append(f"{action} ({d.why}).")
    lines.append(f"Model {a.model}, prompt {a.prompt_version}. Wrong? Correct it in the CES review page.")
    return "\n".join(lines)


def assessment_tags(a: "Assessment", d: "Decision") -> tuple[list[str], list[str]]:
    add, remove = [], []
    (add if d.needs_review else remove).append(REVIEW_TAG)
    (add if d.escalate else remove).append(ESCALATED_TAG)
    return add, remove


# ------------------------------------------------------------------------------------------ fake

class FakeZendesk:
    """JSON-file backed Zendesk. `reference_time` in the file acts as "now" so results are reproducible.

    Writes are applied in memory and, if `state_path` is given, saved there (the dataset file is
    never modified).
    """

    def __init__(self, path: str | Path, state_path: str | Path | None = None):
        self.path = Path(path)
        doc = json.loads(self.path.read_text())
        self.doc = doc
        self._tickets = {t["id"]: t for t in doc["tickets"]}
        self._users = {u["id"]: u for u in doc["users"]}
        self._now = datetime.fromisoformat(doc["reference_time"])
        self.eval_ticket_ids: list[int] = doc.get("eval_ticket_ids", [])
        self.state_path = Path(state_path) if state_path else None
        self._agent_user = {"id": 1, "name": "CES Agent", "role": "agent", "team": "Automation"}
        self._users.setdefault(1, self._agent_user)

    def get_ticket(self, ticket_id: int) -> dict:
        return self._tickets[ticket_id]

    def requester_tickets(self, requester_id: int) -> list[dict]:
        return sorted((t for t in self._tickets.values() if t["requester_id"] == requester_id),
                      key=lambda t: t["created_at"])

    def get_user(self, user_id: int) -> dict:
        return self._users[user_id]

    def now(self) -> datetime:
        return self._now

    def ticket_url(self, ticket_id: int) -> str:
        return f"fake://tickets/{ticket_id}"

    def ensure_fields(self) -> dict[str, int | str]:
        return {k: k for k in FIELD_TITLES}

    def write_assessment(self, ticket_id: int, a: "Assessment", d: "Decision") -> None:
        t = self._tickets[ticket_id]
        values = {"ces_reason": format_reason(a, d)}
        if not a.error:
            values.update(ces_score=a.ces, ces_topic=a.topic, ces_urgency=a.urgency)
        fields = {cf["id"]: cf for cf in t["custom_fields"]}
        for k, v in values.items():
            if k in fields:
                fields[k]["value"] = v
            else:
                t["custom_fields"].append({"id": k, "value": v})
        add, remove = assessment_tags(a, d)
        t["tags"] = sorted((set(t["tags"]) | set(add)) - set(remove))
        self._save(t)

    def write_correction(self, ticket_id: int, ces: int, topic: str, urgency: str, note: str) -> None:
        t = self._tickets[ticket_id]
        fields = {cf["id"]: cf for cf in t["custom_fields"]}
        old = {k: (fields.get(k) or {}).get("value") for k in ("ces_score", "ces_topic", "ces_urgency", "ces_reason")}
        text = format_correction(old["ces_reason"], {"ces": old["ces_score"], "topic": old["ces_topic"],
                                                     "urgency": old["ces_urgency"]}, ces, topic, urgency, note)
        for k, v in {"ces_score": ces, "ces_topic": topic, "ces_urgency": urgency, "ces_reason": text}.items():
            if k in fields:
                fields[k]["value"] = v
            else:
                t["custom_fields"].append({"id": k, "value": v})
        t["tags"] = sorted((set(t["tags"]) - {REVIEW_TAG}) | {REVIEWED_TAG})
        self._save(t)

    def _save(self, t: dict) -> None:
        t["updated_at"] = self._now.isoformat().replace("+00:00", "Z")
        if self.state_path:
            self.state_path.write_text(json.dumps(self.doc, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------------------------------ real

class ZendeskError(RuntimeError):
    pass


class OAuthClientCredentials(httpx.Auth):
    """httpx auth flow for a Zendesk confidential OAuth client (client_credentials grant).

    The access token lives only in memory and is never logged. It is fetched on first use,
    renewed shortly before `expires_in` runs out, and renewed once more if the API answers 401.
    """

    REFRESH_MARGIN_S = 60

    def __init__(self, subdomain: str, client_id: str, client_secret: str, scope: str = "read write"):
        self.token_url = f"https://{subdomain}.zendesk.com/oauth/tokens"
        # The scope must be named: a token requested without one is issued but carries no scopes
        # (every call -> 403). It must also lie within the client's allowed scopes (else 400 invalid_scope).
        self._form = {"grant_type": "client_credentials", "client_id": client_id,
                      "client_secret": client_secret, "scope": scope}
        self._token: str | None = None
        self._expires_at = 0.0
        self.token_requests = 0

    requires_response_body = True

    def _token_request(self):
        self.token_requests += 1
        return httpx.Request("POST", self.token_url, json=self._form)

    def _store(self, resp) -> None:
        if resp.status_code != 200:
            try:
                d = resp.json()
                detail = f"{d.get('error')}: {d.get('error_description')}"
            except Exception:
                detail = resp.text[:200]
            raise ZendeskError(f"POST /oauth/tokens -> {resp.status_code}: {detail}")
        data = resp.json()
        self._token = data["access_token"]
        exp = data.get("expires_in")
        self._expires_at = time.monotonic() + exp - self.REFRESH_MARGIN_S if exp else float("inf")

    def auth_flow(self, request):
        if self._token is None or time.monotonic() >= self._expires_at:
            self._store((yield self._token_request()))
        request.headers["Authorization"] = f"Bearer {self._token}"
        response = yield request
        if response.status_code == 401:          # revoked or expired early: renew once, retry once
            self._store((yield self._token_request()))
            request.headers["Authorization"] = f"Bearer {self._token}"
            yield request

    def __repr__(self) -> str:                   # never show the secret or the token
        return f"OAuthClientCredentials(token_url={self.token_url!r})"


class RealZendesk:
    """Zendesk REST API v2.

    `auth` is an httpx auth object: OAuthClientCredentials (default, see from_env) or a
    `("{email}/token", api_token)` tuple for accounts that use API tokens.
    """

    def __init__(self, subdomain: str, auth, transport=None, field_ids: dict | None = None):
        self.subdomain = subdomain
        self.http = httpx.Client(base_url=f"https://{subdomain}.zendesk.com/api/v2",
                                 auth=auth, timeout=30, transport=transport)
        self._users: dict[int, dict] = {}
        self._groups: dict[int, str] | None = None
        self._field_ids = {k: int(v) for k, v in (field_ids or {}).items() if v}

    @classmethod
    def from_env(cls) -> "RealZendesk":
        env = os.environ
        sub = env.get("ZENDESK_SUBDOMAIN")
        if env.get("ZENDESK_OAUTH_CLIENT_ID") or env.get("ZENDESK_OAUTH_CLIENT_SECRET"):
            need = ("ZENDESK_SUBDOMAIN", "ZENDESK_OAUTH_CLIENT_ID", "ZENDESK_OAUTH_CLIENT_SECRET")
        else:
            need = ("ZENDESK_SUBDOMAIN", "ZENDESK_EMAIL", "ZENDESK_API_TOKEN")
        missing = [k for k in need if not env.get(k)]
        if missing:
            raise ZendeskError(f"missing settings: {', '.join(missing)}")
        if "ZENDESK_OAUTH_CLIENT_ID" in need:
            auth = OAuthClientCredentials(sub, env["ZENDESK_OAUTH_CLIENT_ID"], env["ZENDESK_OAUTH_CLIENT_SECRET"],
                                          env.get("ZENDESK_OAUTH_SCOPE") or "read write")
        else:
            auth = (f"{env['ZENDESK_EMAIL']}/token", env["ZENDESK_API_TOKEN"])
        ids = {k: env.get(f"ZENDESK_FIELD_{k.upper()}") for k in FIELD_TITLES}
        return cls(sub, auth, field_ids=ids)

    # http ------------------------------------------------------------------
    def request(self, method: str, path: str, **kw) -> dict:
        for attempt in range(5):
            r = self.http.request(method, path, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(60, float(r.headers.get("Retry-After", 2 ** attempt))))
                continue
            if r.status_code >= 400:
                raise ZendeskError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
            return r.json() if r.content else {}
        raise ZendeskError(f"{method} {path}: gave up after retries")

    def _paged(self, path: str, key: str) -> list[dict]:
        out, url = [], path
        while url:
            data = self.request("GET", url)
            out += data.get(key, [])
            url = data.get("next_page")
            if url:
                url = url.split("/api/v2", 1)[1]
        return out

    def me(self) -> dict:
        return self.request("GET", "/users/me.json")["user"]

    # read ------------------------------------------------------------------
    def get_ticket(self, ticket_id: int) -> dict:
        t = self.request("GET", f"/tickets/{ticket_id}.json")["ticket"]
        comments = self._paged(f"/tickets/{ticket_id}/comments.json", "comments")
        t["comments"] = [{"id": c["id"], "author_id": c["author_id"], "public": c["public"], "body": c["body"],
                          "created_at": c["created_at"], "via": c.get("via", {})} for c in comments]
        t["audits"] = self._paged(f"/tickets/{ticket_id}/audits.json", "audits")
        own = {str(v) for v in self.ensure_fields().values()}
        for a in t["audits"]:  # mark our writes so the fact code can skip their side effects
            if any(str(e.get("field_name")) in own for e in a.get("events", [])):
                a["ces_agent_write"] = True
        return t

    def requester_tickets(self, requester_id: int) -> list[dict]:
        ts = self._paged(f"/users/{requester_id}/tickets/requested.json", "tickets")
        return sorted(ts, key=lambda t: t["created_at"])

    def _group_names(self) -> dict[int, str]:
        if self._groups is None:
            self._groups = {g["id"]: g["name"] for g in self._paged("/groups.json", "groups")}
        return self._groups

    def get_user(self, user_id: int) -> dict:
        if user_id not in self._users:
            u = self.request("GET", f"/users/{user_id}.json")["user"]
            if u.get("role") in ("agent", "admin"):
                u["team"] = self._group_names().get(u.get("default_group_id"), "Support")
            self._users[user_id] = u
        return self._users[user_id]

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def ticket_url(self, ticket_id: int) -> str:
        return f"https://{self.subdomain}.zendesk.com/agent/tickets/{ticket_id}"

    # write -----------------------------------------------------------------
    def ensure_fields(self) -> dict[str, int | str]:
        if len(self._field_ids) == len(FIELD_TITLES):
            return dict(self._field_ids)
        existing = {f["title"]: f["id"] for f in self._paged("/ticket_fields.json", "ticket_fields")}
        specs = {
            "ces_score": {"type": "integer", "description": "Customer Effort Score 1-7 (7 = highest effort), set by the CES agent."},
            "ces_topic": {"type": "tagger", "description": "Topic set by the CES agent.",
                          "custom_field_options": [{"name": v, "value": f"ces_topic_{v}"} for v in TOPIC_VALUES]},
            "ces_urgency": {"type": "tagger", "description": "Urgency set by the CES agent.",
                            "custom_field_options": [{"name": v, "value": f"ces_urgency_{v}"} for v in URGENCY_VALUES]},
            "ces_reason": {"type": "textarea", "description": "Why the CES agent gave this score (agents only)."},
        }
        for key, title in FIELD_TITLES.items():
            if key in self._field_ids:
                continue
            if title in existing:
                self._field_ids[key] = existing[title]
            else:
                body = {"ticket_field": {"title": title, "active": True, "visible_in_portal": False,
                                         "editable_in_portal": False, **specs[key]}}
                self._field_ids[key] = self.request("POST", "/ticket_fields.json", json=body)["ticket_field"]["id"]
        return dict(self._field_ids)

    def write_assessment(self, ticket_id: int, a: "Assessment", d: "Decision") -> None:
        ids = self.ensure_fields()
        add, remove = assessment_tags(a, d)
        # Full tag list, not additional_tags/remove_tags: Zendesk drops additional_tags when the
        # same update sets tagger fields. Tagger tags are left to the fields themselves.
        current = self.request("GET", f"/tickets/{ticket_id}.json")["ticket"]["tags"]
        keep = [t for t in current if t not in remove + add] if a.error else [
            t for t in current if t not in remove + add and not t.startswith(("ces_topic_", "ces_urgency_"))]
        # No comment: a comment (even a private note) on an unassigned ticket makes Zendesk assign
        # it to us and move it to our default group. Fields + tags only -> no routing side effects.
        fields = [{"id": ids["ces_reason"], "value": format_reason(a, d)}]
        if not a.error:  # a failed score leaves the previous values in place
            fields += [
                {"id": ids["ces_score"], "value": a.ces},
                {"id": ids["ces_topic"], "value": f"ces_topic_{a.topic}"},
                {"id": ids["ces_urgency"], "value": f"ces_urgency_{a.urgency}"},
            ]
        body = {"ticket": {"custom_fields": fields, "tags": keep + add}}
        self.request("PUT", f"/tickets/{ticket_id}.json", json=body)

    def write_correction(self, ticket_id: int, ces: int, topic: str, urgency: str, note: str) -> None:
        """A person's correction: same four fields, one field-only update, review tag swapped."""
        ids = self.ensure_fields()
        t = self.request("GET", f"/tickets/{ticket_id}.json")["ticket"]
        cf = {c["id"]: c["value"] for c in t.get("custom_fields", [])}
        old = {"ces": int(cf[ids["ces_score"]]) if cf.get(ids["ces_score"]) is not None else None,
               "topic": (cf.get(ids["ces_topic"]) or "").removeprefix("ces_topic_") or None,
               "urgency": (cf.get(ids["ces_urgency"]) or "").removeprefix("ces_urgency_") or None}
        text = format_correction(cf.get(ids["ces_reason"]) or "", old, ces, topic, urgency, note)
        tags = [x for x in t["tags"] if x not in (REVIEW_TAG, REVIEWED_TAG)
                and not x.startswith(("ces_topic_", "ces_urgency_"))] + [REVIEWED_TAG]
        body = {"ticket": {"tags": tags, "custom_fields": [
            {"id": ids["ces_score"], "value": ces},
            {"id": ids["ces_topic"], "value": f"ces_topic_{topic}"},
            {"id": ids["ces_urgency"], "value": f"ces_urgency_{urgency}"},
            {"id": ids["ces_reason"], "value": text}]}}
        self.request("PUT", f"/tickets/{ticket_id}.json", json=body)


def make_zendesk(mode: str | None = None, dataset: str | Path = "data/tickets.json", **kw) -> ZendeskClient:
    mode = mode or os.environ.get("ZENDESK_MODE", "fake")
    if mode == "real":
        return RealZendesk.from_env()
    return FakeZendesk(dataset, **kw)

