"""Comment text renderers.

The generator decides the *structure* of every ticket (who writes when, which cues must appear)
as a CommentBrief. A renderer only turns a brief into prose:

* TemplateRenderer - offline, deterministic, hand-written fragments (default).
* LLMRenderer      - Claude writes the prose from the same brief; responses are cached on disk.

Labels never depend on the renderer.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import templates as T
from ..pricing import cost_usd
from .labeling import ISSUES


@dataclass(frozen=True)
class CommentBrief:
    kind: str  # customer_initial | customer_follow_up | agent_ack | agent_handoff_out | agent_handoff_in
    #            internal_note | prior_customer | prior_agent_fix | prior_customer_thanks
    issue: str
    customer: str
    shop: str
    language: str = "fluent"
    emotion: int = 0
    secondary_issue: str | None = None
    agent: str | None = None
    team: str | None = None
    next_team: str | None = None
    # cues the text MUST convey; everything else must NOT be implied
    outage: bool = False
    not_now: bool = False             # blocking issue, but shop closed / not live yet
    secondary_not_now: bool = False   # same, for a blocking secondary issue
    reopen: str | None = None         # date after the reference time, e.g. "Friday 4 December"
    channel_switches: int = 0
    repeated_explanation: bool = False
    mention_prior: int = 0            # number of earlier tickets to mention (0 = don't)
    polite: bool = False
    is_repeat_of_prior: bool = False  # prior ticket that is not the first one
    extra: dict = field(default_factory=dict)

    def key(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]


def _pick(rng: random.Random, options: list[str]) -> str:
    return rng.choice(options)


class TemplateRenderer:
    name = "template"

    def render(self, b: CommentBrief, rng: random.Random) -> str:
        lang = b.language
        txt = T.ISSUE_TEXT[b.issue]
        first = b.customer.split()[0]

        if b.kind == "customer_initial":
            parts: list[str] = []
            opener = _pick(rng, T.EMOTION_OPEN[b.emotion][lang])
            if opener:
                parts.append(opener)
            if b.mention_prior:
                style = "limited" if lang == "limited" else ("fluent_polite" if b.polite else "fluent")
                parts.append(_pick(rng, T.MENTION_PRIOR[style]).format(
                    ordinal=T.ORDINAL[min(b.mention_prior, 4)], short=_pick(rng, txt["short"])))
            body_key = "body_limited" if lang == "limited" else "body"
            parts.append(_pick(rng, txt[body_key]).format(shop=b.shop))
            if b.outage:
                parts.append(_pick(rng, T.OUTAGE[b.issue][lang]))
            elif b.not_now:
                parts.append(_pick(rng, T.NOT_NOW[b.issue][lang]).format(reopen=b.reopen))
            if b.channel_switches:
                parts.append(_pick(rng, T.CHANNEL_SWITCH[min(b.channel_switches, 2)][lang]))
            if b.repeated_explanation:
                parts.append(_pick(rng, T.REPEATED_EXPLANATION[lang]))
            text = " ".join(parts)
            if b.secondary_issue:
                sec = T.ISSUE_TEXT[b.secondary_issue]
                sec_body = _pick(rng, sec["body_limited" if lang == "limited" else "body"]).format(shop=b.shop)
                if b.secondary_not_now:
                    sec_body += " " + _pick(rng, T.NOT_NOW[b.secondary_issue][lang]).format(reopen=b.reopen)
                text += "\n\n" + _pick(rng, T.SECONDARY_INTRO[lang]) + " " + sec_body
            close = _pick(rng, T.EMOTION_CLOSE[b.emotion][lang])
            return f"{_pick(rng, T.GREETING[lang])}\n\n{text}\n\n{close}\n{first}\n{b.shop}"

        if b.kind == "customer_follow_up":
            text = _pick(rng, T.FOLLOW_UP[b.emotion][lang])
            if b.repeated_explanation:
                text += " " + _pick(rng, T.REPEATED_EXPLANATION[lang])
            return f"{text}\n{first}"

        if b.kind == "agent_ack":
            return _pick(rng, T.AGENT_ACK).format(customer=first) + f"\n\n{b.agent}\n{b.team}"
        if b.kind == "agent_handoff_out":
            return _pick(rng, T.AGENT_HANDOFF_OUT).format(customer=first, next_team=b.next_team) + f"\n\n{b.agent}\n{b.team}"
        if b.kind == "agent_handoff_in":
            return _pick(rng, T.AGENT_HANDOFF_IN).format(customer=first, agent=b.agent.split()[0], team=b.team)
        if b.kind == "internal_note":
            return _pick(rng, T.INTERNAL_NOTE).format(next_team=b.next_team, team=b.team)

        if b.kind == "prior_customer":
            body = _pick(rng, txt["prior_body"])
            if b.is_repeat_of_prior:
                body = ("It's happening again. " if lang == "fluent" else "Again same problem. ") + body
            return f"{_pick(rng, T.GREETING[lang])}\n\n{body}\n\n{first}\n{b.shop}"
        if b.kind == "prior_agent_fix":
            return f"Hi {first}, " + _pick(rng, txt["agent_fix"]) + f"\n\n{b.agent}\n{b.team}"
        if b.kind == "prior_customer_thanks":
            return _pick(rng, T.THANKS[lang]) + f"\n{first}"

        raise ValueError(f"unknown brief kind {b.kind!r}")


# ---------------------------------------------------------------------------------- LLM renderer

_LLM_SYSTEM = """You write realistic support-ticket comments for a synthetic test dataset.
Setting: a Belgian company sells POS terminals and ordering software to cafés and bakeries.
Customers write in English (sometimes non-native). Write ONLY the comment body, as the named
author would write it in a Zendesk ticket. Keep it short (1-6 sentences), plain text, no markdown.

You get a JSON brief. Follow it exactly:
- Convey every cue listed under "must_convey", in your own words, unambiguously.
- Do NOT imply any cue listed under "must_not_convey" (for example: do not mention phoning or
  chatting with support unless asked; do not say customers are waiting unless asked; do not say
  you had to explain things again unless asked).
- Match the emotion level (0 calm and polite .. 3 angry, may use caps/exclamation marks) and the
  language level ("limited" = simple, broken but understandable English).
- Never mention scores, effort ratings, urgency labels or this brief."""


class LLMRenderer:
    """Renders briefs with Claude. Cached by brief key + model so re-generation is free/stable."""

    name = "llm"

    def __init__(self, model: str | None = None, cache_dir: Path = Path("data/.text_cache")):
        import anthropic  # optional dependency: uv sync --extra llm

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("CES_MODEL") or "claude-sonnet-5-5"
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.fallback = TemplateRenderer()
        self.stats = {"calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
        self._pending: dict[str, CommentBrief] = {}
        self._lock = threading.Lock()

    def _uses_llm(self, b: CommentBrief) -> bool:
        # Agent boilerplate and one-line thanks stay templated: no effort cues, saves tokens.
        return b.kind.startswith("customer") or b.kind == "prior_customer"

    def _path(self, b: CommentBrief) -> Path:
        return self.cache_dir / f"{self.model}-{b.key()}.json"

    def collector(self) -> "_Collector":
        """A renderer that records which briefs need LLM text and returns placeholders."""
        return _Collector(self)

    def render_pending(self, workers: int = 8) -> None:
        todo = [b for b in self._pending.values() if not self._path(b).exists()]
        self.stats["cache_hits"] += len(self._pending) - len(todo)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for fut in as_completed([ex.submit(self._call, b) for b in todo]):
                fut.result()
        self._pending.clear()

    def _instructions(self, b: CommentBrief) -> dict:
        must, must_not = [], []
        if b.outage:
            must.append("the shop is open right now and sales are blocked; customers are waiting")
        else:
            must_not.append("shop open right now / customers waiting")
        if b.not_now:
            must.append(f"the shop is currently closed (or not live yet) and reopens / goes live on {b.reopen}; "
                        "the problem must be fixed before then. Use that date; do not say 'tomorrow'")
        if b.secondary_not_now:
            must.append(f"for the second issue too: the shop is closed until {b.reopen}, so it is not blocking sales right now")
        if b.channel_switches:
            must.append(f"the customer already tried {b.channel_switches + 1} contact channels (e.g. phone and chat) without success")
        else:
            must_not.append("having tried phone, chat or other channels")
        if b.repeated_explanation:
            must.append("the customer has had to explain the problem again to different people")
        else:
            must_not.append("having to explain the problem again")
        if b.mention_prior:
            must.append(f"this is contact number {b.mention_prior + 1} about the same problem")
        if b.secondary_issue:
            must.append(f"also raise a second, unrelated issue: {T.ISSUE_TEXT[b.secondary_issue]['subject'][0]}")
        return {"must_convey": must, "must_not_convey": must_not}

    def render(self, b: CommentBrief, rng: random.Random) -> str:
        if not self._uses_llm(b):
            return self.fallback.render(b, rng)
        path = self._path(b)
        if not path.exists():
            self._call(b)
        return json.loads(path.read_text())["body"]

    def _call(self, b: CommentBrief) -> None:
        brief = {
            "comment_kind": b.kind,
            "author": b.customer,
            "business": b.shop,
            "problem": T.ISSUE_TEXT[b.issue]["subject"][0],
            "emotion_level": b.emotion,
            "language_level": b.language,
            "politeness": "very polite and apologetic" if b.polite else "normal",
            **({"note": "the problem has happened before and is back"} if b.is_repeat_of_prior else {}),
            **self._instructions(b),
        }
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=_LLM_SYSTEM,
            output_config={
                "effort": "low",
                "format": {
                    "type": "json_schema",
                    "schema": {
                        "type": "object",
                        "properties": {"body": {"type": "string"}},
                        "required": ["body"],
                        "additionalProperties": False,
                    },
                },
            },
            messages=[{"role": "user", "content": json.dumps(brief, ensure_ascii=False)}],
        )
        if resp.stop_reason != "end_turn":
            raise RuntimeError(f"brief {b.key()}: unexpected stop_reason {resp.stop_reason}")
        text = next(blk.text for blk in resp.content if blk.type == "text")
        body = json.loads(text)["body"].strip()
        self._path(b).write_text(json.dumps({"brief": brief, "body": body}, ensure_ascii=False, indent=1))
        with self._lock:
            self.stats["calls"] += 1
            self.stats["input_tokens"] += resp.usage.input_tokens
            self.stats["output_tokens"] += resp.usage.output_tokens
            self.stats["cost_usd"] += cost_usd(self.model, resp.usage.input_tokens, resp.usage.output_tokens)


class _Collector:
    """Pass-1 stand-in for LLMRenderer: same rng consumption, placeholder text."""

    def __init__(self, owner: LLMRenderer):
        self.owner = owner

    def render(self, b: CommentBrief, rng: random.Random) -> str:
        if not self.owner._uses_llm(b):
            return self.owner.fallback.render(b, rng)
        self.owner._pending[b.key()] = b
        return f"<pending {b.key()}>"


def make_renderer(mode: str) -> TemplateRenderer | LLMRenderer:
    if mode == "template":
        return TemplateRenderer()
    if mode == "llm":
        return LLMRenderer()
    raise ValueError(f"unknown text mode {mode!r}")
