"""Detectors for text-only effort cues in customer comments.

Used only to validate the generated dataset (does the text really show the factor the label
was computed from, and only when it should?). Not used by the scorer.
"""

from __future__ import annotations

import re

CUE_PATTERNS: dict[str, re.Pattern[str]] = {
    "outage_during_hours": re.compile(
        r"\b(open right now|middle of (lunch|the morning rush)|customers? (are )?wait(ing)?\b|"
        r"shop is open now|opening day|opened the doors)",
        re.IGNORECASE,
    ),
    "channel_switches": re.compile(
        r"\b(call(ed|ing)? (your|the|support)|called twice|try to call|tri(ed|ying) (calling|to call|the chat|chat)|"
        r"try the chat|on the phone|by phone)",
        re.IGNORECASE,
    ),
    "repeated_explanation": re.compile(
        r"\b(explain(ed)? (this|everything|it all|the whole)|explain again|explaining (it|this|everything) again|"
        r"repeat(ing)? (myself|everything))",
        re.IGNORECASE,
    ),
}


def detect_cues(texts: list[str]) -> dict[str, bool]:
    joined = "\n".join(texts)
    return {name: bool(p.search(joined)) for name, p in CUE_PATTERNS.items()}
