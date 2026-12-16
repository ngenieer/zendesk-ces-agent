"""What to do with an assessment: escalate, flag for review, or nothing.

The review band comes from the backtest (reports/backtest_notes.md): across 546 Sonnet
assessments, every run-to-run flip of the escalation decision was a 4 <-> 5 change, and 58 of the
60 wrong escalation decisions had predicted CES 5. Scores in the band are kept but flagged so a
lead looks at them, instead of trusting a coin-flip near the threshold.
"""

from __future__ import annotations

from dataclasses import dataclass

ESCALATE_CES = 5
REVIEW_BAND = (4, 5)  # inclusive


@dataclass(frozen=True)
class Decision:
    escalate: bool       # post to Slack
    needs_review: bool   # tag `ces_needs_review` and mark the alert "please check"
    why: str


def decide(ces: int, urgency: str, confidence: str, error: str | None = None) -> Decision:
    if error:
        return Decision(False, True, f"scoring failed ({error}); manual review")
    escalate = ces >= ESCALATE_CES or urgency == "urgent"
    in_band = REVIEW_BAND[0] <= ces <= REVIEW_BAND[1]
    review = in_band or confidence == "low"
    reasons = []
    if ces >= ESCALATE_CES:
        reasons.append(f"CES {ces} >= {ESCALATE_CES}")
    if urgency == "urgent":
        reasons.append("urgent")
    if in_band:
        reasons.append(f"CES {ces} is in the review band {REVIEW_BAND[0]}-{REVIEW_BAND[1]}")
    if confidence == "low":
        reasons.append("low model confidence")
    return Decision(escalate, review, "; ".join(reasons) or "no action")
