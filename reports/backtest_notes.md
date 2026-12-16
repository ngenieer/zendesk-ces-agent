# Backtest notes: run `20261216T2319`, claude-sonnet-5-5, effort low, prompt v1-a481d713

Hand-written analysis of `reports/backtest.md`. **The prompt was not changed after seeing these
results.** It was committed (b48856f) before the first run.

## Headline

* CES within ±1: 92% (runs: 92 / 95 / 91%). Exact: 36%. QWK 0.88.
* High effort (CES ≥ 5): recall 100% in all 3 runs. Precision 69% (67-71%).
* Topic 100%. Urgency 82%.
* Reproducibility: the CES value changed between runs on 22% of tickets, and the escalation
  decision changed on 8%. All 7 decision flips were on tickets with gold CES 3-4 near the threshold.
* Cost: $0.0049 per ticket, 2.9 s median latency. 273 calls cost $1.33.

## Failure types (diagnosis across all 273 assessments)

| # | Failure type | Evidence | Owner |
|---|---|---|---|
| F1 | **Normal friction listed as an effort signal.** The rubric says one transfer and one follow-up are normal, but the model often lists them anyway. | `multiple_handoffs` listed with ≤ 1 reassignment in 143/273 assessments; `follow_ups` listed with ≤ 1 follow-up in 99/273; `long_resolution_time` listed under 2 days in 31/273. | prompt |
| F2 | **Systematic +1 at the low and middle levels.** This follows from F1. | Mean (pred − gold): +0.85 at gold 1, +0.78 at 3, +0.64 at 4. All 10 false alarms are gold 3-4 tickets predicted 5. | prompt / policy |
| F3 | **Slight compression at the top.** | Gold 7 predicted 6 in 5/7 tickets (mean −0.62). No escalation impact. | prompt |
| D1 | **Dataset bug: urgency evaluated at the wrong time.** A "shop closed, needs fixing before we reopen tomorrow" ticket written days ago is scored at reference time, when the shop is open again and still blocked. The model calls it `urgent`, which is reasonable; the gold rule says `high`. | 5 of the 6 high→urgent urgency errors. | dataset |
| D2 | **Dataset ambiguity: secondary blocking issue.** The text of a second problem ("terminal won't turn on") does not say whether the shop is open. | 1 high→urgent error (#45504). | dataset |

What works: the model never missed a text-only cue. There were 0 misses of channel switching,
re-explaining, blocked-while-open or repeat contact across all runs. The trap cases (angry first
contact, polite fourth contact, quiet handoffs, text-only effort) were all within ±1 with correct
escalation decisions.

## Proposed next steps (not done; need a decision)

1. **Fix D1/D2 in the dataset generator.** "Not now" phrasing must still be true at the reference
   time (e.g. closed today, or a go-live date in the future), and secondary blocking issues get
   explicit open/closed phrasing. This is a label-definition fix found by the backtest. It is
   disclosed here and does not change the prompt.
2. **Address F1 with a dev/test split.** Generate a separate dev set (seed 43) and iterate the
   prompt there only. Run the seed-42 set once, at the end, as the test. Candidate change:
   restate the "normal friction" thresholds inside the signal definitions.
3. **Policy question for the client.** Is the model wrong in F2, or is the rule too lenient? The
   model treats "one polite follow-up plus ~2 days without a real answer" as friction. A real
   support lead might agree. Only the client's labelled tickets can settle this.

---

# Backtest v1b: run `20261216T2341`, same prompt v1-a481d713, dataset with D1/D2 fixed

Gold labels were byte-identical to v1. Only the text of 19 "blocked, but not right now" tickets
changed (see the change log in `data/labeling_rules.md`).

| | v1 | v1b |
|---|---|---|
| CES within ±1 | 92% | 93% |
| QWK | 0.88 | 0.88 |
| High-effort recall / precision | 100% / 69% | 100% / 69% |
| Escalation rule precision / recall | 62% / 100% | **71%** / 100% |
| Urgency accuracy | 82% | **86%** |
| high → urgent errors | 6 | **0** |
| Escalation decision identical in 3 runs | 92% | 97% |
| Cost | $1.33 | $1.37 |

D1 fully explained the high → urgent errors. The remaining urgency errors are over-calls
(normal → high 6, low → high 3), mostly money-adjacent questions read as "owed money". F1/F2
(normal friction listed as signals, +0.6 bias) are unchanged, as expected with the same prompt.

## Needs-review band

Added `ces_agent/decision.py`: CES 4-5 or low confidence → `needs_review`. In both runs the flag
covers about 33% of tickets and, in run 1 of each backtest, all wrong escalation decisions
(10/10, 10/10) and all decision flips (7/7, 3/3). Across all 546 assessments it covers 58/60 wrong
decisions; the 2 uncovered ones are predictions of 6 on gold-4 tickets. See README, "The review band".
