# Dataset summary (generated)

Gold labels come from the rules in `labeling_rules.md`, not from an LLM. They represent
*our* rule-based definition of effort, not a real support team's judgement.

- Labelled tickets: **91**
- High effort (CES >= 5): **22 (24.2%)**
- Would escalate under the default rule (CES >= 5 or urgent): 25 (27.5%)

| CES | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| tickets | 27 | 11 | 17 | 14 | 7 | 8 | 7 |

| topic | count |
|---|---|
| billing | 31 |
| hardware | 26 |
| onboarding | 22 |
| other | 12 |

| urgency | count |
|---|---|
| low | 27 |
| normal | 26 |
| high | 31 |
| urgent | 7 |

| trap | count | CES values |
|---|---|---|
| - | 64 | [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 5, 5, 7, 7, 7, 7] |
| angry_first_contact | 6 | [1, 1, 1, 1, 1, 2] |
| limited_english | 5 | [1, 3, 3, 7, 7] |
| polite_fourth_contact | 5 | [5, 5, 5, 6, 6] |
| quiet_structural_effort | 3 | [6, 6, 6] |
| text_only_effort | 3 | [6, 6, 6] |
| two_topics | 5 | [1, 2, 2, 4, 7] |

Text mode: `llm`. Generation time: 59.2s. Model `claude-sonnet-5-5`: 233 API calls this run, 0 cache hits, 158,885 input / 23,153 output tokens, cost $0.549 (this run; cached briefs cost nothing).
