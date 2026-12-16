"""Rule-based gold labels.

The ONLY source of gold labels for the synthetic dataset. Labels are a pure function of the
scenario factors; no LLM is involved. The rules are documented in data/labeling_rules.md, and
that document must be kept in sync with this module (tests/test_labeling.py checks the examples).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

Topic = Literal["billing", "hardware", "onboarding", "other"]
Urgency = Literal["low", "normal", "high", "urgent"]
Impact = Literal["blocking", "money", "degraded", "question"]

HIGH_EFFORT_THRESHOLD = 5


@dataclass(frozen=True)
class Issue:
    key: str
    topic: Topic
    impact: Impact


# Issue catalog. `impact` drives urgency; `topic` is the gold topic.
ISSUES: dict[str, Issue] = {
    i.key: i
    for i in [
        # billing
        Issue("double_charge", "billing", "money"),
        Issue("payout_missing", "billing", "money"),
        Issue("wrong_vat_invoice", "billing", "degraded"),
        Issue("cancel_subscription", "billing", "question"),
        Issue("fee_question", "billing", "question"),
        # hardware
        Issue("terminal_wont_boot", "hardware", "blocking"),
        Issue("card_reader_declines", "hardware", "blocking"),
        Issue("printer_offline", "hardware", "degraded"),
        Issue("cash_drawer_stuck", "hardware", "degraded"),
        Issue("replacement_delivery", "hardware", "degraded"),
        # onboarding
        Issue("go_live_blocked", "onboarding", "blocking"),
        Issue("menu_import_fails", "onboarding", "degraded"),
        Issue("bank_account_link", "onboarding", "degraded"),
        Issue("staff_logins", "onboarding", "question"),
        # other
        Issue("online_ordering_sync", "other", "degraded"),
        Issue("feature_request", "other", "question"),
        Issue("data_export", "other", "question"),
    ]
}

_IMPACT_RANK: dict[Impact, int] = {"question": 0, "degraded": 1, "money": 2, "blocking": 3}


@dataclass(frozen=True)
class Factors:
    """Effort factors of one scenario ticket.

    Structural factors (visible in ticket metadata / history):
        prior_contacts, handoffs, follow_ups, resolution_delay_days
    Text-only factors (visible only in what the customer writes):
        channel_switches, outage_during_hours, repeated_explanation, emotion
    Style-only (no label effect): language
    """

    issue: str
    secondary_issue: str | None = None
    prior_contacts: int = 0          # earlier tickets by the same requester about this problem
    handoffs: int = 0                # assignee changes on the current ticket (initial assignment excluded)
    follow_ups: int = 0              # customer comments after the first one on the current ticket
    resolution_delay_days: int = 0   # whole days since the first contact about this problem
    channel_switches: int = 0        # customer says they also tried phone/chat/etc.
    outage_during_hours: bool = False  # sales blocked right now, while the shop is open
    repeated_explanation: bool = False  # customer says they had to explain it again
    emotion: int = 0                 # 0 calm .. 3 angry. Deliberately NOT used for CES.
    language: Literal["fluent", "limited"] = "fluent"

    def validate(self) -> None:
        if self.issue not in ISSUES:
            raise ValueError(f"unknown issue {self.issue!r}")
        if self.secondary_issue is not None:
            if self.secondary_issue not in ISSUES:
                raise ValueError(f"unknown secondary issue {self.secondary_issue!r}")
            if ISSUES[self.secondary_issue].topic == ISSUES[self.issue].topic:
                raise ValueError("secondary issue must have a different topic")
        for name in ("prior_contacts", "handoffs", "follow_ups", "resolution_delay_days", "channel_switches"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if not 0 <= self.emotion <= 3:
            raise ValueError("emotion must be 0..3")
        if self.outage_during_hours and ISSUES[self.issue].impact != "blocking":
            raise ValueError("outage_during_hours requires a blocking primary issue")
        if self.prior_contacts and self.resolution_delay_days < self.prior_contacts + 1:
            raise ValueError("resolution_delay_days must be >= prior_contacts + 1")
        if self.resolution_delay_days > 21:
            raise ValueError("resolution_delay_days must be <= 21 (30-day lookback window)")


@dataclass(frozen=True)
class GoldLabel:
    ces: int
    topic: Topic
    secondary_topic: Topic | None
    urgency: Urgency
    effort_points: int
    point_breakdown: dict[str, int]

    @property
    def high_effort(self) -> bool:
        return self.ces >= HIGH_EFFORT_THRESHOLD

    def as_dict(self) -> dict:
        d = asdict(self)
        d["high_effort"] = self.high_effort
        return d


def max_impact(f: Factors) -> Impact:
    impacts = [ISSUES[f.issue].impact]
    if f.secondary_issue:
        impacts.append(ISSUES[f.secondary_issue].impact)
    return max(impacts, key=_IMPACT_RANK.__getitem__)


def effort_points(f: Factors) -> dict[str, int]:
    """Points per effort factor. CES = 1 + total points, capped at 7."""
    return {
        "prior_contacts": min(f.prior_contacts, 3),
        "handoffs": 0 if f.handoffs <= 1 else (1 if f.handoffs == 2 else 2),
        "follow_ups": 1 if f.follow_ups >= 2 else 0,
        "resolution_delay": 0 if f.resolution_delay_days < 2 else (1 if f.resolution_delay_days < 7 else 2),
        "channel_switches": 1 if f.channel_switches >= 1 else 0,
        "repeated_explanation": 1 if f.repeated_explanation else 0,
        "outage_during_hours": 1 if f.outage_during_hours else 0,
        # emotion: intentionally 0. Tone is not effort (see labeling_rules.md).
    }


def urgency(f: Factors) -> Urgency:
    impact = max_impact(f)
    if impact == "blocking":
        return "urgent" if f.outage_during_hours else "high"
    if impact == "money":
        return "high"
    if impact == "degraded":
        return "normal"
    return "low"


def label(f: Factors) -> GoldLabel:
    f.validate()
    breakdown = effort_points(f)
    points = sum(breakdown.values())
    return GoldLabel(
        ces=min(7, 1 + points),
        topic=ISSUES[f.issue].topic,
        secondary_topic=ISSUES[f.secondary_issue].topic if f.secondary_issue else None,
        urgency=urgency(f),
        effort_points=points,
        point_breakdown=breakdown,
    )
