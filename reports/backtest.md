# Backtest report

*Generated 2026-12-17 08:43 KST · scorer `replay of 20261216T2341-claude-sonnet-5-5-low-v1-a481d713.jsonl` · model `claude-sonnet-5-5` · effort `low` · prompt `v1-a481d713` · dataset `data/tickets.json` (llm text) · 91 tickets × 3 run(s)*

> **Read this first.** The tickets are synthetic and the gold labels come from explicit rules (`data/labeling_rules.md`), not from a real support team. The scorer's rubric (`ces_agent/prompt.py`) describes the same effort principles in words, without the point formula. So these numbers show whether the scorer applies a clear effort policy consistently. They do not show agreement with any particular team. That needs the client's own historical tickets (see the checklist at the end).

## Headline (run 1)

| metric | value |
|---|---|
| CES exact match | 35% |
| CES within ±1 | 93% |
| Quadratic weighted kappa | 0.88 |
| Mean abs. error / bias (pred − gold) | 0.71 / +0.60 |
| High effort (CES ≥ 5) precision | 69% (22/32) |
| High effort (CES ≥ 5) recall | 100% (22/22) |
| Escalation rule (CES ≥ 5 or urgent) precision / recall | 71% / 100% |
| Topic accuracy (primary topic) | 100% |
| Urgency accuracy | 86% |
| Reproducibility: CES identical in all 3 runs | 81% |
| Reproducibility: high-effort decision identical in all 3 runs | 97% |
| Needs-review flag (CES 4-5 or low confidence): share of tickets | 32% |
| Needs-review flag: wrong high-effort decisions it covers | 10/10 |
| Needs-review flag: decision flips it covers | 3/3 |
| Cost per ticket (mean, one run) | $0.0050 |
| Latency per ticket p50 / p95 | 2.8s / 3.7s |
| Errors (API / refusals) | 0 |

![CES confusion](ces_confusion.png)

## CES confusion matrix (run 1)

| gold \ predicted | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| **1** | 7 | 16 | 4 | 0 | 0 | 0 | 0 |
| **2** | 0 | 3 | 7 | 1 | 0 | 0 | 0 |
| **3** | 0 | 0 | 5 | 11 | 1 | 0 | 0 |
| **4** | 0 | 0 | 0 | 5 | 9 | 0 | 0 |
| **5** | 0 | 0 | 0 | 0 | 2 | 5 | 0 |
| **6** | 0 | 0 | 0 | 0 | 0 | 8 | 0 |
| **7** | 0 | 0 | 0 | 0 | 0 | 5 | 2 |

## Missed high-effort tickets (0)

Gold CES ≥ 5 but predicted < 5. These customers would not have been escalated.

_None._

## False alarms (10)

Predicted CES ≥ 5 but gold < 5. These cost senior attention.

| ticket | gold | pred | trap | gold factors | signals the model listed | model reason |
|---|---|---|---|---|---|---|
| #42105 | 4 | 5 | - | 1 handoffs, 8d open, tried other channels, tone 1/3 | channel_switching, long_resolution_time, multiple_handoffs, other | First ticket on this problem, but the customer already tried phone and chat before emailing, has waited 8 days, and was transferred once with only a holding reply since. Old tickets are about unrelated topics (VAT, fees). Several friction points combine, but the shop can still operate, so CES 5 rather than higher. |
| #43211 | 4 | 5 | - | 2 handoffs, 3d open, tried other channels, tone 2/3 | multiple_handoffs, long_resolution_time, channel_switching, other | First ticket on this problem, but it has been open 3 days with two handoffs (Customer Care -> Hardware -> L2), no substantive help yet, and the customer already tried phone and chat. Selling is blocked but the shop is closed until 7 Dec, so urgency is high rather than urgent. |
| #43522 | 4 | 5 | - | 1 handoffs, 2 follow-ups, 3d open, tried other channels, tone 3/3 | follow_ups, channel_switching, long_resolution_time, multiple_handoffs | Customer already tried phone and chat before the ticket, chased twice, waited 3 days with no fix, and was transferred once to Hardware. Several combined friction points but a single ticket and no repeated re-explanation, so high rather than extreme effort; the angry tone was not counted. |
| #43811 | 4 | 5 | - | 1 handoffs, 1 follow-ups, 2d open, tried other channels, re-explained, tone 1/3 | channel_switching, multiple_handoffs, repeated_explanation, follow_ups, long_resolution_time | First ticket on this problem, but the customer already tried phone and chat, was handed from Customer Care to Onboarding, had to re-explain, and has chased once with the issue still unresolved after 2 days. Several friction points combine without a long history, so CES 5; the import failure is not stated to block selling, so urgency is normal. |
| #43865 | 4 | 5 | - | 1 handoffs, 2 follow-ups, 2d open, re-explained, tone 3/3 | repeated_explanation, follow_ups, multiple_handoffs, long_resolution_time | Customer says this is the third time explaining the same fee issue to different people, plus two unanswered follow-ups, a transfer and about two days open. That is high effort but not yet extreme, since there are no earlier tickets and the shop is still operating. Urgency is high because they say they are being overcharged versus their contract. |
| #44559 | 4 | 5 | - | 1 earlier tickets, 2 handoffs, 1 follow-ups, 5d open, tone 2/3 | repeat_contact, multiple_handoffs, follow_ups, long_resolution_time, other | Second ticket on the same unresolved card reader fault over 5 days, with 2 handoffs (Care, Hardware, L2) and a chasing follow-up, which together make high effort. Selling is blocked but the shop is closed until 3 December, so urgency is high, not urgent. |
| #44815 | 3 | 5 | - | 1 earlier tickets, 1 handoffs, 1 follow-ups, 5d open, tone 0/3 | repeat_contact, multiple_handoffs, follow_ups, repeated_explanation, long_resolution_time | Third contact about the same staff login question (earlier closed ticket #42725 plus this ticket and its follow-up) over 5 days, with one handoff to Onboarding and still no substantive answer. Effort is high but not extreme: only one transfer and no sign of other channels or a blocked business. |
| #45127 | 4 | 5 | - | 1 earlier tickets, 1 handoffs, 2 follow-ups, 2d open, tone 2/3 | repeat_contact, follow_ups, multiple_handoffs, repeated_explanation | This is the second contact about the same staff login problem (earlier ticket closed without a working answer), with two unanswered chasers within hours and a transfer to Onboarding. Several friction points combine, but it spans only about 2 days and the shop is not blocked, so effort is high but not extreme. |
| #45160 | 4 | 5 | two_topics | 1 earlier tickets, 2 handoffs, 1 follow-ups, 4d open, tone 1/3 | repeat_contact, follow_ups, multiple_handoffs, long_resolution_time | Fee question is a repeat (closed #42900 plus this ticket with a follow-up), 4 days unanswered, and passed through 3 teams with 2 reassignments, with no answer given yet. The older bank verification ticket is unrelated and not counted. The cash drawer not opening is a new second problem; it is a hardware issue and could hinder cash sales, so urgency is high rather than urgent since it is unclear if she can still sell. |
| #45311 | 4 | 5 | - | 1 earlier tickets, 1 handoffs, 2 follow-ups, 6d open, tone 0/3 | repeat_contact, follow_ups, multiple_handoffs, long_resolution_time | Second ticket on the same cash drawer fault (first one closed without a fix), 6 days unresolved, two chasers within hours and one handoff to Hardware. Several friction points together but no sign of channel switching or re-explaining, so 5 rather than higher. |

## Other misses of 2+ points (5)

| ticket | gold | pred | trap | gold factors | signals the model listed | model reason |
|---|---|---|---|---|---|---|
| #44285 | 1 | 3 | - | 1 handoffs, 1 follow-ups, 1d open, tone 0/3 | multiple_handoffs, follow_ups, repeated_explanation | First ticket about this problem, but it was transferred once to Billing and the customer had to repeat the same request after a ~21 hour silence from the agent whose reply did not answer the question. That is one routing step plus one follow-up, so some effort but no pattern; the request itself is a low-urgency admin change. |
| #44295 | 1 | 3 | - | 1 follow-ups, 1d open, tone 1/3 | follow_ups, long_resolution_time | First ticket on this problem with one polite follow-up and about two days without a real answer (only a 'checking with the team' reply), so one to two friction points, no handoffs or repeat contacts. Urgency is high because the shop is closed until 5 December, so card payments are blocked but not right now. |
| #44360 | 1 | 3 | - | 1 follow-ups, 1d open, tone 0/3 | follow_ups, long_resolution_time | First ticket on this problem with no handoffs, but one polite follow-up and about two days open with only a holding reply from the agent, so one clear friction point. Not stated as blocking sales (receipt printer offline, no mention of being unable to take orders), so urgency is normal. |
| #44407 | 2 | 4 | two_topics | 2 handoffs, 1 follow-ups, 1d open, tone 1/3 | multiple_handoffs, follow_ups, long_resolution_time | First contact about this problem, but there has been one follow-up, two handoffs (Customer Care -> Onboarding -> Tech L2) and no substantive answer after about 1.5 days, which makes several moderate friction points. The VAT invoice question has not been addressed at all, but neither issue blocks selling, so urgency is normal. |
| #44944 | 1 | 3 | - | 1 handoffs, 1 follow-ups, 0d open, tone 1/3 | follow_ups, multiple_handoffs | First contact on this problem (the earlier VAT ticket is unrelated) with one polite follow-up and one transfer to the right team, both normal routing friction, and the ticket is under a day old. The menu import is failing but there is no sign sales are blocked, so effort is low-moderate. |

## Results by case type (run 1)

![Results by case type](trap_results.png)

| case type | n | exact | within ±1 | high-effort decision correct | topic correct | gold → predicted CES |
|---|---|---|---|---|---|---|
| Angry tone, first contact (should be low) | 6 | 83% | 100% | 100% | 100% | 1→1, 1→2, 1→1, 1→1, 1→1, 2→2 |
| Polite tone, 4th contact (should be high) | 5 | 60% | 100% | 100% | 100% | 6→6, 6→6, 5→5, 5→6, 5→6 |
| Limited English | 5 | 60% | 100% | 100% | 100% | 1→1, 3→3, 7→6, 7→6, 3→3 |
| Two topics in one ticket | 5 | 20% | 80% | 80% | 100% | 2→2, 2→4, 4→5, 1→2, 7→6 |
| Quiet ticket passed between teams (high) | 3 | 100% | 100% | 100% | 100% | 6→6, 6→6, 6→6 |
| Effort visible only in text (high) | 3 | 100% | 100% | 100% | 100% | 6→6, 6→6, 6→6 |
| Regular tickets (no trap) | 64 | 22% | 92% | 86% | 100% | - |

## Topic

Primary-topic accuracy 100%. On the 5 two-topic tickets, the secondary topic was also identified in 5/5.

| gold \ predicted | billing | hardware | onboarding | other |
|---|---|---|---|---|
| **billing** | 31 | 0 | 0 | 0 |
| **hardware** | 0 | 26 | 0 | 0 |
| **onboarding** | 0 | 0 | 22 | 0 |
| **other** | 0 | 0 | 0 | 12 |

## Urgency

Accuracy 86%.

| gold \ predicted | low | normal | high | urgent |
|---|---|---|---|---|
| **low** | 22 | 2 | 3 | 0 |
| **normal** | 1 | 18 | 6 | 1 |
| **high** | 0 | 0 | 31 | 0 |
| **urgent** | 0 | 0 | 0 | 7 |

## Reproducibility (3 independent runs per ticket)

The current Claude models do not accept `temperature`, so run-to-run variation cannot be switched off and is measured instead. Each ticket was scored independently in every run.

| what changed between runs | tickets | share |
|---|---|---|
| CES value | 17 | 19% |
| high-effort decision (CES ≥ 5 or not) | 3 | 3% |
| topic | 0 | 0% |
| urgency | 10 | 11% |

Tickets whose high-effort decision flipped: #42105 (gold 4, runs [5, 4, 5]), #43852 (gold 4, runs [4, 5, 5]), #44815 (gold 3, runs [5, 4, 5]).

| run | n | exact | within ±1 | QWK | high-effort precision | high-effort recall |
|---|---|---|---|---|---|---|
| 1 | 91 | 35% | 93% | 0.88 | 69% | 100% |
| 2 | 91 | 35% | 95% | 0.88 | 71% | 100% |
| 3 | 91 | 38% | 96% | 0.90 | 67% | 100% |

## Cost and latency

|  | value |
|---|---|
| API calls | 273 |
| Total cost of this backtest | $1.37 |
| Mean cost per scored ticket | $0.0050 |
| Tokens in / out (all calls) | 858,432 / 81,990 |
| Latency p50 / p95 / max | 2.8s / 3.7s / 4.2s |
| Projected cost for 1,000 tickets / month | $5.02 |

Cost assumes list prices in `ces_agent/pricing.py`. The fixed rubric is sent as a cached system prompt, so most input tokens after the first call are cache reads.

## Before going live: checklist

1. **Re-run this backtest on 150-300 of the client's real, closed tickets** labelled by two support leads independently. Measure their agreement with each other first. The scorer only has to come close to that ceiling, not beat it.
2. **Agree the rubric wording with the support lead** (anchors, what counts as a handoff, the 30-day window). Every wording change gets a new prompt version and a re-run of the backtest before it ships.
3. **Shadow mode for 2 weeks.** Score every new or updated ticket and write the fields, but do not post to Slack. Each day, leads review the high scores and a random sample of low scores.
4. **Tune the alert threshold on shadow data.** Pick CES ≥ 5 or ≥ 6 from how many alerts per day the team can act on, and from the missed-ticket list. Missing a high-effort customer costs more than one extra alert.
5. **Watch the correction rate.** Leads' edits are logged in the `decisions` table. Over 15% corrected, or a steady drift in one direction, triggers a rubric review using the exported corrections.
6. **Pin the model version** and re-run this backtest before any model or prompt change. Keep the recorded runs for comparison.
7. **Failure handling.** If the API errors or refuses, the ticket gets a 'needs manual review' tag instead of a score. Use no silent fallback to another model.
8. **Privacy.** Ticket text goes to the Anthropic API. Confirm the client's data processing terms, and keep payment card data out of the comments sent.

## Prompt change log

- `v1-a481d713`: initial rubric. Not tuned on this dataset.
