"""Human-readable names for effort-signal types, shared by the Zendesk reason field and Slack."""

from __future__ import annotations

import re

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
