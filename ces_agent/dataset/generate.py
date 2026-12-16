"""Generate the synthetic Zendesk ticket dataset.

    python -m ces_agent.dataset.generate                 # template text (offline)
    python -m ces_agent.dataset.generate --text llm      # Claude-written text, same structure & labels

Pipeline:
    scenarios.yaml -> sampled Factors (seeded) -> gold labels (labeling.py, rules only)
                   -> ticket structure (comments, audits, prior tickets) -> text (renderer)
                   -> self-checks -> data/tickets.json, data/gold_labels.csv, data/dataset_summary.md
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import time
from collections import Counter
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from dotenv import load_dotenv

from ..facts import compute_facts, parse_ts
from . import templates as T
from .cues import detect_cues
from .labeling import HIGH_EFFORT_THRESHOLD, ISSUES, Factors, GoldLabel, label
from .render import CommentBrief, make_renderer

FACTOR_KEYS = [f.name for f in fields(Factors) if f.name not in ("issue", "secondary_issue")]
CURRENT_CHANNELS = ["email"] * 5 + ["web"] * 3 + ["chat"] * 2


@dataclass
class Scenario:
    scenario_id: str
    archetype: str
    trap: str | None
    factors: Factors
    gold: GoldLabel
    unrelated_history: int


# ------------------------------------------------------------------------------------ sampling

def sample_scenarios(cfg: dict, rng: random.Random) -> list[Scenario]:
    all_issues = list(ISSUES)
    out: list[Scenario] = []
    for arch in cfg["archetypes"]:
        issues = all_issues if arch["issues"] == "all" else arch["issues"]
        lo, hi = arch["ces_range"]
        for n in range(arch["count"]):
            for _attempt in range(5000):
                issue = rng.choice(issues)
                secondary = None
                if arch.get("secondary_issue"):
                    secondary = rng.choice([i for i in all_issues if ISSUES[i].topic != ISSUES[issue].topic])
                values = {k: rng.choice(arch["factors"][k]) for k in FACTOR_KEYS}
                f = Factors(issue=issue, secondary_issue=secondary, **values)
                try:
                    g = label(f)
                except ValueError:
                    continue
                if lo <= g.ces <= hi:
                    break
            else:
                raise RuntimeError(f"could not sample archetype {arch['id']} within ces_range")
            unrelated = 0
            if rng.random() < cfg.get("unrelated_history_rate", 0):
                unrelated = rng.choice([1, 1, 2])
            out.append(Scenario(f"{arch['id']}-{n + 1:02d}", arch["id"], arch.get("trap"), f, g, unrelated))
    return out


# ---------------------------------------------------------------------------------- structure

class Builder:
    def __init__(self, now: datetime, rng: random.Random, renderer, text_rng: random.Random):
        self.now = now
        self.rng = rng
        self.text_rng = text_rng  # separate stream: changing the renderer never changes structure
        self.renderer = renderer
        self.users: list[dict] = []
        self.orgs: list[dict] = []
        self.tickets: list[dict] = []
        self._uid = 900_000
        self._cid = 7_000_000
        self.agents = []
        for a in T.AGENTS:
            self.agents.append(self._add_user(a["name"], "agent", team=a["team"]))
        self._used_shops: set[str] = set()

    def _render(self, brief: CommentBrief) -> str:
        return self.renderer.render(brief, self.text_rng)

    # ids ---------------------------------------------------------------
    def _add_user(self, name: str, role: str, **extra) -> dict:
        self._uid += self.rng.randint(1, 40)
        u = {"id": self._uid, "name": name, "role": role, **extra}
        self.users.append(u)
        return u

    def _next_cid(self) -> int:
        self._cid += self.rng.randint(1, 9)
        return self._cid

    def _ts(self, dt: datetime) -> str:
        return dt.astimezone().astimezone(self.now.tzinfo).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def _agent(self, team: str | None = None, exclude: dict | None = None) -> dict:
        pool = [a for a in self.agents if (team is None or a["team"] == team) and a is not exclude]
        if not pool:
            pool = [a for a in self.agents if a is not exclude]
        return self.rng.choice(pool)

    def _new_customer(self, language: str) -> tuple[dict, str]:
        while True:
            shop = f"{self.rng.choice(T.SHOP_PREFIX)} {self.rng.choice(T.SHOP_NAME)}"
            if shop not in self._used_shops:
                self._used_shops.add(shop)
                break
        org = {"id": 360_000 + len(self.orgs) * 17 + 3, "name": shop, "city": self.rng.choice(T.CITIES)}
        self.orgs.append(org)
        name = f"{self.rng.choice(T.FIRST_NAMES)} {self.rng.choice(T.LAST_NAMES)}"
        user = self._add_user(name, "end-user", organization_id=org["id"],
                              email=f"owner{self._uid}@example.com",
                              locale=self.rng.choice(["nl-BE", "fr-BE", "en-GB"]) if language == "fluent" else
                              self.rng.choice(["nl-BE", "fr-BE", "tr", "ar", "pt"]))
        return user, shop

    def _comment(self, author: dict, body: str, at: datetime, public: bool = True, channel: str = "email") -> dict:
        return {"id": self._next_cid(), "author_id": author["id"], "public": public, "body": body,
                "created_at": self._ts(at), "via": {"channel": channel}}

    def _ticket(self, subject: str, requester: dict, assignee: dict | None, created: datetime,
                updated: datetime, status: str, channel: str, comments: list[dict], audits: list[dict]) -> dict:
        t = {
            "id": None,  # assigned after sorting by creation time
            "subject": subject,
            "description": comments[0]["body"],
            "status": status,
            "priority": None,
            "type": None,
            "via": {"channel": channel},
            "requester_id": requester["id"],
            "organization_id": requester["organization_id"],
            "assignee_id": assignee["id"] if assignee else None,
            "group_id": None,
            "tags": [],
            "custom_fields": [{"id": k, "value": None} for k in ("ces_score", "ces_topic", "ces_urgency")],
            "created_at": self._ts(created),
            "updated_at": self._ts(updated),
            "comments": comments,
            "audits": audits,
        }
        self.tickets.append(t)
        return t

    def _assign_audit(self, at: datetime, prev: dict | None, new: dict) -> dict:
        return {"created_at": self._ts(at), "events": [{"type": "Change", "field_name": "assignee_id",
                                                        "previous_value": prev["id"] if prev else None,
                                                        "value": new["id"]}]}

    # closed tickets ------------------------------------------------------
    def _closed_ticket(self, requester: dict, shop: str, issue: str, created: datetime, language: str,
                       repeat: bool) -> dict:
        topic = ISSUES[issue].topic
        agent = self._agent(T.TOPIC_TEAM[topic])
        channel = self.rng.choice(CURRENT_CHANNELS)
        base = dict(issue=issue, customer=requester["name"], shop=shop, language=language)
        c1 = self._render(CommentBrief(kind="prior_customer", is_repeat_of_prior=repeat, **base))
        t1 = created + timedelta(hours=self.rng.uniform(0.5, 6))
        c2 = self._render(CommentBrief(kind="prior_agent_fix", agent=agent["name"], team=agent["team"], **base))
        comments = [self._comment(requester, c1, created, channel=channel), self._comment(agent, c2, t1)]
        end = t1
        if self.rng.random() < 0.6:
            end = t1 + timedelta(hours=self.rng.uniform(0.2, 3))
            c3 = self._render(CommentBrief(kind="prior_customer_thanks", **base))
            comments.append(self._comment(requester, c3, end, channel=channel))
        subject = self.rng.choice(T.ISSUE_TEXT[issue]["subject"])
        audits = [self._assign_audit(created + timedelta(minutes=5), None, agent)]
        return self._ticket(subject, requester, agent, created, end + timedelta(days=4), "closed", channel, comments, audits)

    # current ticket ------------------------------------------------------
    def build(self, sc: Scenario) -> dict:
        f, rng = sc.factors, self.rng
        requester, shop = self._new_customer(f.language)
        topic = ISSUES[f.issue].topic

        # unrelated history: 60-200 days old, different issue
        for _ in range(sc.unrelated_history):
            other = rng.choice([i for i in ISSUES if i != f.issue])
            self._closed_ticket(requester, shop, other, self.now - timedelta(days=rng.uniform(60, 200)),
                                f.language, repeat=False)

        # timeline: first contact is exactly `resolution_delay_days` whole days ago
        frac = rng.uniform(0.05, 0.2) if f.outage_during_hours else rng.uniform(0.05, 0.85)
        first_contact = self.now - timedelta(days=f.resolution_delay_days + frac)
        if f.prior_contacts:
            current_created = self.now - timedelta(days=frac if f.outage_during_hours else rng.uniform(0.05, 0.9))
            span = current_created - first_contact
            for k in range(f.prior_contacts):
                at = first_contact + span * (k / f.prior_contacts)
                self._closed_ticket(requester, shop, f.issue, at, f.language, repeat=k > 0)
        else:
            current_created = first_contact

        # comment plan
        slots = ["handoff"] * f.handoffs + ["nudge"] * f.follow_ups
        rng.shuffle(slots)
        if f.handoffs == 0 and rng.random() < 0.6:
            slots.insert(0, "ack")
        # repeated explanation goes into a follow-up written after a handoff, when possible
        rep_in_followup = False
        if f.repeated_explanation and f.handoffs and f.follow_ups:
            first_h = slots.index("handoff")
            rep_in_followup = "nudge" in slots[first_h:] and rng.random() < 0.5

        channel = rng.choice(CURRENT_CHANNELS)
        blocking = "blocking" in (ISSUES[f.issue].impact, ISSUES[f.secondary_issue].impact if f.secondary_issue else "")
        # only the primary issue has outage phrasing; secondary blocking issues are rare and phrased plainly
        primary_blocking = ISSUES[f.issue].impact == "blocking"
        mention = f.prior_contacts if f.prior_contacts and (sc.trap == "polite_fourth_contact" or rng.random() < 0.6) else 0
        base = dict(issue=f.issue, customer=requester["name"], shop=shop, language=f.language, emotion=f.emotion)
        secondary_blocking = bool(f.secondary_issue) and ISSUES[f.secondary_issue].impact == "blocking"
        reopen = None
        if (primary_blocking or secondary_blocking) and not f.outage_during_hours:
            reopen = (self.now + timedelta(days=self.text_rng.randint(2, 6))).strftime("%A %-d %B")
        initial = CommentBrief(
            kind="customer_initial", secondary_issue=f.secondary_issue, reopen=reopen,
            secondary_not_now=secondary_blocking and not f.outage_during_hours,
            outage=f.outage_during_hours, not_now=primary_blocking and not f.outage_during_hours,
            channel_switches=f.channel_switches, repeated_explanation=f.repeated_explanation and not rep_in_followup,
            mention_prior=mention, polite=sc.trap == "polite_fourth_contact", **base)
        assert blocking or not f.outage_during_hours

        end = self.now - timedelta(hours=rng.uniform(0.3, 3))
        if end <= current_created:
            end = current_created + (self.now - current_created) * 0.8
        n = len(slots)
        times = sorted(current_created + (end - current_created) * ((i + 1) / (n + 1)) for i in range(n))
        times = [max(t, current_created + timedelta(minutes=5)) for t in times]  # initial comment stays first

        comments = [self._comment(requester, self._render(initial), current_created, channel=channel)]
        audits = []
        assignee = self._agent("Customer Care")
        audits.append(self._assign_audit(current_created + timedelta(minutes=3), None, assignee))
        team_path = [T.TOPIC_TEAM[topic], "Technical Support L2", "Customer Care", T.TOPIC_TEAM[topic]]
        hand_i = 0
        rep_pending = rep_in_followup
        seen_handoff = False
        nudge_i = 0
        for slot, at in zip(slots, times):
            if slot == "ack":
                body = self._render(CommentBrief(kind="agent_ack", agent=assignee["name"], team=assignee["team"], **base))
                comments.append(self._comment(assignee, body, at))
            elif slot == "handoff":
                next_team = team_path[hand_i % len(team_path)]
                if next_team == assignee["team"]:
                    next_team = "Technical Support L2" if assignee["team"] != "Technical Support L2" else T.TOPIC_TEAM[topic]
                new = self._agent(next_team, exclude=assignee)
                if rng.random() < 0.5:
                    note = self._render(CommentBrief(kind="internal_note", agent=assignee["name"], team=assignee["team"],
                                                             next_team=new["team"], **base))
                    comments.append(self._comment(assignee, note, at - timedelta(minutes=2), public=False))
                else:
                    out = self._render(CommentBrief(kind="agent_handoff_out", agent=assignee["name"],
                                                            team=assignee["team"], next_team=new["team"], **base))
                    comments.append(self._comment(assignee, out, at - timedelta(minutes=2)))
                audits.append(self._assign_audit(at, assignee, new))
                intro = self._render(CommentBrief(kind="agent_handoff_in", agent=new["name"], team=new["team"], **base))
                comments.append(self._comment(new, intro, at + timedelta(hours=rng.uniform(1, 20)) if at + timedelta(hours=20) < self.now else at + timedelta(minutes=10)))
                assignee = new
                hand_i += 1
                seen_handoff = True
            else:  # nudge
                rep_here = rep_pending and seen_handoff
                nudge_i += 1
                brief = CommentBrief(kind="customer_follow_up", repeated_explanation=rep_here, extra={"n": nudge_i}, **base)
                used = {c["body"] for c in comments}
                for _ in range(50):  # never repeat the exact same follow-up text in one ticket
                    body = self._render(brief)
                    if body not in used:
                        break
                comments.append(self._comment(requester, body, at, channel=channel))
                if rep_here:
                    rep_pending = False
        comments.sort(key=lambda c: c["created_at"])

        subject = rng.choice(T.ISSUE_TEXT[f.issue]["subject"])
        if f.prior_contacts and rng.random() < 0.5:
            subject = rng.choice(["Again: ", "Still not fixed: ", "Re: "]) + subject
        has_agent = any(c["author_id"] != requester["id"] and c["public"] for c in comments)
        status = "open" if has_agent or f.handoffs else "new"
        updated = parse_ts(comments[-1]["created_at"])
        t = self._ticket(subject, requester, assignee, current_created, updated, status, channel, comments, audits)
        t["_scenario"] = sc  # stripped before writing
        return t


# ----------------------------------------------------------------------------------- checking

def check(tickets: list[dict], scenarios_by_ticket: dict[int, Scenario], now: datetime, strict_text: bool) -> list[str]:
    problems: list[str] = []
    by_req: dict[int, list[dict]] = {}
    for t in tickets:
        by_req.setdefault(t["requester_id"], []).append(t)
    for tid, sc in scenarios_by_ticket.items():
        t = next(x for x in tickets if x["id"] == tid)
        f = sc.factors
        facts = compute_facts(t, by_req[t["requester_id"]], now)
        expect = {
            "recent_prior_tickets": f.prior_contacts,
            "assignee_changes": f.handoffs,
            "customer_follow_ups": f.follow_ups,
            "days_since_first_contact": f.resolution_delay_days,
            "older_tickets": sc.unrelated_history,
        }
        for k, v in expect.items():
            if getattr(facts, k) != v:
                problems.append(f"{sc.scenario_id}: fact {k}={getattr(facts, k)} expected {v}")
        customer_texts = [c["body"] for c in t["comments"] if c["author_id"] == t["requester_id"]]
        cues = detect_cues(customer_texts)
        want = {"outage_during_hours": f.outage_during_hours, "channel_switches": f.channel_switches > 0,
                "repeated_explanation": f.repeated_explanation}
        for k, v in want.items():
            if cues[k] != v:
                msg = f"{sc.scenario_id}: text cue {k} detected={cues[k]} expected={v}"
                problems.append(msg if strict_text else "WARN " + msg)
    return problems


def check_no_leakage(tickets_json: str) -> list[str]:
    bad = ["ces_range", "archetype", "gold", "effort_points", "high_effort", "polite_fourth", "scenario"]
    return [f"leak: {w!r} appears in tickets.json" for w in bad if w in tickets_json]


# ------------------------------------------------------------------------------------- output

def summarize(scenarios: list[Scenario]) -> str:
    n = len(scenarios)
    ces = Counter(s.gold.ces for s in scenarios)
    high = sum(s.gold.high_effort for s in scenarios)
    topic = Counter(s.gold.topic for s in scenarios)
    urg = Counter(s.gold.urgency for s in scenarios)
    traps = Counter(s.trap or "-" for s in scenarios)
    esc = sum(s.gold.high_effort or s.gold.urgency == "urgent" for s in scenarios)
    lines = [
        "# Dataset summary (generated)",
        "",
        "Gold labels come from the rules in `labeling_rules.md`, not from an LLM. They represent",
        "*our* rule-based definition of effort, not a real support team's judgement.",
        "",
        f"- Labelled tickets: **{n}**",
        f"- High effort (CES >= {HIGH_EFFORT_THRESHOLD}): **{high} ({high / n:.1%})**",
        f"- Would escalate under the default rule (CES >= 5 or urgent): {esc} ({esc / n:.1%})",
        "",
        "| CES | " + " | ".join(str(i) for i in range(1, 8)) + " |",
        "|---|" + "---|" * 7,
        "| tickets | " + " | ".join(str(ces.get(i, 0)) for i in range(1, 8)) + " |",
        "",
        "| topic | count |", "|---|---|", *[f"| {k} | {v} |" for k, v in sorted(topic.items())],
        "",
        "| urgency | count |", "|---|---|",
        *[f"| {k} | {urg.get(k, 0)} |" for k in ("low", "normal", "high", "urgent")],
        "",
        "| trap | count | CES values |", "|---|---|---|",
        *[f"| {k} | {v} | {sorted(s.gold.ces for s in scenarios if (s.trap or '-') == k)} |"
          for k, v in sorted(traps.items())],
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", default="data/scenarios.yaml")
    ap.add_argument("--out", default="data")
    ap.add_argument("--text", choices=["template", "llm"], default="template")
    ap.add_argument("--seed", type=int, default=None, help="override seed from scenarios.yaml")
    ap.add_argument("--workers", type=int, default=8, help="parallel LLM calls (--text llm)")
    args = ap.parse_args(argv)
    load_dotenv()

    cfg = yaml.safe_load(Path(args.scenarios).read_text())
    seed = args.seed if args.seed is not None else cfg["seed"]
    now = datetime.fromisoformat(cfg["reference_time"])

    scenarios = sample_scenarios(cfg, random.Random(seed))
    # text rng is separate so switching renderer never changes structure or labels
    struct_rng = random.Random(seed + 1)
    renderer = make_renderer(args.text)
    order = list(range(len(scenarios)))
    struct_rng.shuffle(order)  # interleave archetypes in time / id order

    def build_all(r):
        b = Builder(now, random.Random(seed + 1 + 1000), r, random.Random(seed + 2))
        for i in order:
            b.build(scenarios[i])
        return b

    t0 = time.monotonic()
    if args.text == "llm":
        # pass 1 collects every brief, the briefs are rendered in parallel into the cache,
        # pass 2 rebuilds the identical structure reading text from the cache
        build_all(renderer.collector())
        renderer.render_pending(workers=args.workers)
    builder = build_all(renderer)
    elapsed = time.monotonic() - t0

    builder.tickets.sort(key=lambda t: t["created_at"])
    next_id = 41_000
    for t in builder.tickets:
        next_id += struct_rng.randint(3, 60)
        t["id"] = next_id
    scenarios_by_ticket = {t["id"]: t.pop("_scenario") for t in builder.tickets if "_scenario" in t}

    problems = check(builder.tickets, scenarios_by_ticket, now, strict_text=args.text == "template")
    doc = {
        "reference_time": cfg["reference_time"],
        "text_mode": args.text,
        "users": builder.users,
        "organizations": builder.orgs,
        "tickets": builder.tickets,
        "eval_ticket_ids": sorted(scenarios_by_ticket),
    }
    payload = json.dumps(doc, ensure_ascii=False, indent=1)
    problems += check_no_leakage(payload)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tickets.json").write_text(payload + "\n")
    with (out / "gold_labels.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ticket_id", "scenario_id", "archetype", "trap", "ces", "high_effort", "topic",
                    "secondary_topic", "urgency", "effort_points", "issue", "secondary_issue",
                    *FACTOR_KEYS, "unrelated_history"])
        for tid, sc in sorted(scenarios_by_ticket.items()):
            fd = asdict(sc.factors)
            w.writerow([tid, sc.scenario_id, sc.archetype, sc.trap or "", sc.gold.ces, int(sc.gold.high_effort),
                        sc.gold.topic, sc.gold.secondary_topic or "", sc.gold.urgency, sc.gold.effort_points,
                        fd["issue"], fd["secondary_issue"] or "", *[fd[k] for k in FACTOR_KEYS], sc.unrelated_history])
    summary = summarize(list(scenarios_by_ticket.values()))
    gen_line = f"\nText mode: `{args.text}`. Generation time: {elapsed:.1f}s."
    if args.text == "llm":
        st = renderer.stats
        gen_line += (f" Model `{renderer.model}`: {st['calls']} API calls this run, {st['cache_hits']} cache hits, "
                     f"{st['input_tokens']:,} input / {st['output_tokens']:,} output tokens, "
                     f"cost ${st['cost_usd']:.3f} (this run; cached briefs cost nothing).")
    summary += gen_line + "\n"
    if args.text == "llm" and renderer.stats["calls"]:
        log = out / "generation_log.md"
        if not log.exists():
            log.write_text("# LLM text generation log\n\nOne line per run that made API calls (cache hits are free).\n\n")
        with log.open("a") as fh:
            fh.write(f"- {datetime.now().astimezone():%Y-%m-%d %H:%M} seed={seed}:{gen_line.strip()[len('Text mode: `llm`. '):]}\n")
    (out / "dataset_summary.md").write_text(summary)

    print(summary)
    print(f"tickets.json: {len(builder.tickets)} tickets total ({len(scenarios_by_ticket)} labelled, "
          f"{len(builder.tickets) - len(scenarios_by_ticket)} history), text={args.text}")
    errors = [p for p in problems if not p.startswith("WARN")]
    for p in problems:
        print(p)
    if errors:
        raise SystemExit(f"{len(errors)} dataset check(s) failed")
    print("all dataset checks passed" if not problems else f"{len(problems)} warning(s)")


if __name__ == "__main__":
    main()
