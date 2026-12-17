"""Load a subset of the synthetic tickets into a real (trial) Zendesk account.

    python -m ces_agent.zendesk_seed --dry-run          # show the plan, no API calls
    python -m ces_agent.zendesk_seed                    # load ~18 tickets with their history
    python -m ces_agent.zendesk_seed --check-notifications

Safety:
* Tickets are created with the Ticket Import API (POST /imports/tickets), which does not run
  triggers, so no "we received your request" emails are sent.
* Requesters get @example.com addresses (reserved, undeliverable) and are created verified, so
  no verification email is sent either.
* After loading, every ticket's audits are scanned for Notification/email events, and any found
  are reported (--check-notifications re-runs only that scan).
* Everything created is tagged `ces_demo`, and groups are named "... (CES demo)", so the demo
  data is easy to find and remove.

Time shift: the dataset's "now" is its reference_time. All timestamps are moved forward by
(real now - reference_time), and dates written in the text ("reopen on Friday 4 December") by the
same number of days, so the tickets look exactly as old to the scorer as they do in the dataset.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from .zendesk import RealZendesk

DEMO_TAG = "ces_demo"
GROUP_SUFFIX = " (CES demo)"
MAP_PATH = Path("data/.zendesk_seed_map.json")
PICK = {  # trap -> how many tickets
    "angry_first_contact": 3, "polite_fourth_contact": 3, "limited_english": 2, "two_topics": 2,
    "quiet_structural_effort": 2, "text_only_effort": 2,
}
REGULAR_CES = [1, 3, 4, 5, 7]  # one regular ticket per gold CES value
WEEKDAY_DATE = re.compile(r"\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday) (\d{1,2}) (December|January)\b")


def select(gold_path: Path) -> list[dict]:
    rows = sorted(csv.DictReader(gold_path.open()), key=lambda r: int(r["ticket_id"]))
    out, taken = [], defaultdict(int)
    for r in rows:
        if r["trap"] in PICK and taken[r["trap"]] < PICK[r["trap"]]:
            taken[r["trap"]] += 1
            out.append(r)
    for ces in REGULAR_CES:
        r = next((r for r in rows if not r["trap"] and int(r["ces"]) == ces), None)
        if r:
            out.append(r)
    return out


class Shifter:
    def __init__(self, reference: datetime, now: datetime):
        self.offset = now - reference - timedelta(minutes=5)  # land just before "now"
        self.days = round(self.offset.total_seconds() / 86400)
        self.reference = reference

    def ts(self, value: str) -> str:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00")) + self.offset
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def text(self, body: str) -> str:
        def repl(m: re.Match) -> str:
            month = 12 if m.group(3) == "December" else 1
            year = self.reference.year + (1 if month == 1 else 0)
            d = datetime(year, month, int(m.group(2))) + timedelta(days=self.days)
            return d.strftime("%A %-d %B")
        return WEEKDAY_DATE.sub(repl, body)


def build_plan(dataset: Path, gold: Path, now: datetime) -> dict:
    doc = json.loads(dataset.read_text())
    tickets = {t["id"]: t for t in doc["tickets"]}
    users = {u["id"]: u for u in doc["users"]}
    shift = Shifter(datetime.fromisoformat(doc["reference_time"]), now)
    picked = select(gold)
    plan = {"offset_days": shift.days, "tickets": [], "users": {}, "teams": set()}
    for g in picked:
        cur = tickets[int(g["ticket_id"])]
        req = users[cur["requester_id"]]
        plan["users"][req["id"]] = {"name": req["name"], "email": req["email"]}
        history = sorted((t for t in doc["tickets"] if t["requester_id"] == req["id"] and t["id"] != cur["id"]),
                         key=lambda t: t["created_at"])
        for t in history + [cur]:
            is_current = t["id"] == cur["id"]
            # team path from the audits: initial assignee's team, then each new assignee's team
            path = []
            for a in t["audits"]:
                for ev in a["events"]:
                    if ev["field_name"] == "assignee_id":
                        path.append(users[ev["value"]]["team"])
            plan["teams"].update(path)
            plan["tickets"].append({
                "fake_id": t["id"], "current": is_current, "trap": g["trap"] if is_current else None,
                "gold_ces": int(g["ces"]) if is_current else None,
                "requester": req["id"], "subject": t["subject"], "status": t["status"],
                # closed tickets carry "last reply + 4 days" (auto-close) as updated_at, which can lie
                # after the reference time; Zendesk rejects future timestamps, so cap at "now"
                "created_at": shift.ts(t["created_at"]),
                "updated_at": min(shift.ts(t["updated_at"]), shift.ts(doc["reference_time"])),
                "team_path": path,
                "comments": [{"author": "requester" if c["author_id"] == req["id"] else "agent",
                              "agent_name": None if c["author_id"] == req["id"] else users[c["author_id"]]["name"],
                              "body": shift.text(c["body"]), "public": c["public"],
                              "created_at": shift.ts(c["created_at"])} for c in t["comments"]],
            })
    plan["teams"] = sorted(plan["teams"])
    return plan


def _group_sequence(path: list[str]) -> list[str]:
    """Turn the team path into group names, making sure every handoff is a real group change."""
    seq = []
    for team in path:
        name = team + GROUP_SUFFIX
        if seq and seq[-1] == name:  # same team twice in a row: hand off via L2 to keep the count
            name = ("Technical Support L2" if team != "Technical Support L2" else "Customer Care") + GROUP_SUFFIX
        seq.append(name)
    return seq


def load(zd: RealZendesk, plan: dict) -> dict[int, int]:
    me = zd.me()
    groups = {g["name"]: g["id"] for g in zd._paged("/groups.json", "groups")}
    for team in plan["teams"] + ["Technical Support L2", "Customer Care"]:
        name = team + GROUP_SUFFIX
        if name not in groups:
            groups[name] = zd.request("POST", "/groups.json", json={"group": {"name": name}})["group"]["id"]
    user_ids = {}
    for fake_uid, u in plan["users"].items():
        res = zd.request("POST", "/users/create_or_update.json", json={"user": {
            "name": u["name"], "email": u["email"], "role": "end-user", "verified": True, "tags": [DEMO_TAG]}})
        user_ids[fake_uid] = res["user"]["id"]

    mapping = json.loads(MAP_PATH.read_text()) if MAP_PATH.exists() else {}
    for t in plan["tickets"]:
        if str(t["fake_id"]) in mapping:
            continue  # already loaded: re-running is safe
        seq = _group_sequence(t["team_path"])
        comments = [{
            "author_id": user_ids[t["requester"]] if c["author"] == "requester" else me["id"],
            # a trial has one agent seat: agent replies are posted by the API user; the original
            # agent's name is already in the reply text (signature / "Kevin from Hardware here")
            "value": c["body"],
            "public": c["public"], "created_at": c["created_at"],
        } for c in t["comments"]]
        ticket = {
            "requester_id": user_ids[t["requester"]], "subject": t["subject"], "comments": comments,
            "created_at": t["created_at"], "updated_at": t["updated_at"], "status": t["status"],
            "group_id": groups[seq[0]] if seq else None,
            "tags": [DEMO_TAG] + ([f"ces_demo_trap_{t['trap']}"] if t["trap"] else []),
        }
        if t["status"] in ("solved", "closed"):
            ticket["solved_at"] = t["updated_at"]
        real = zd.request("POST", "/imports/tickets.json", json={"ticket": ticket})["ticket"]
        # handoffs: each one is a separate group change, i.e. one audit, like in the dataset
        for name in seq[1:]:
            zd.request("PUT", f"/tickets/{real['id']}.json", json={"ticket": {"group_id": groups[name]}})
        mapping[str(t["fake_id"])] = real["id"]
        MAP_PATH.write_text(json.dumps(mapping, indent=1))
        print(f"  {'current' if t['current'] else 'history'} #{t['fake_id']} -> {zd.ticket_url(real['id'])}"
              f" ({len(seq) - 1 if seq else 0} handoffs)")
    return {int(k): v for k, v in mapping.items()}


def check_notifications(zd: RealZendesk, real_ids: list[int]) -> list[str]:
    found = []
    for rid in real_ids:
        for audit in zd._paged(f"/tickets/{rid}/audits.json", "audits"):
            for ev in audit.get("events", []):
                if ev.get("type") in ("Notification", "Cc", "Tweet", "SMS", "FacebookEvent") or "recipients" in ev:
                    found.append(f"ticket {rid}: {ev.get('type')} via {ev.get('via', {}).get('source', {}).get('rel')} "
                                 f"to {len(ev.get('recipients', []))} recipient(s): {ev.get('subject', '')[:60]}")
    return found


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=Path("data/tickets.json"))
    ap.add_argument("--gold", type=Path, default=Path("data/gold_labels.csv"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check-notifications", action="store_true")
    args = ap.parse_args(argv)
    load_dotenv(".env")

    plan = build_plan(args.dataset, args.gold, datetime.now(timezone.utc))
    cur = [t for t in plan["tickets"] if t["current"]]
    print(f"plan: {len(cur)} evaluation tickets + {len(plan['tickets']) - len(cur)} history tickets, "
          f"{len(plan['users'])} requesters, groups {plan['teams']}, time shift {plan['offset_days']} days")
    if args.dry_run:
        for t in cur:
            print(f"  #{t['fake_id']} gold CES {t['gold_ces']} trap={t['trap'] or '-'} "
                  f"handoffs={max(0, len(t['team_path']) - 1)} comments={len(t['comments'])} '{t['subject']}'")
        return
    zd = RealZendesk.from_env()
    if args.check_notifications:
        ids = list(json.loads(MAP_PATH.read_text()).values())
    else:
        ids = list(load(zd, plan).values())
    found = check_notifications(zd, ids)
    print(f"notification check on {len(ids)} tickets: {len(found)} notification event(s)")
    for f in found:
        print("  " + f)


if __name__ == "__main__":
    main()
