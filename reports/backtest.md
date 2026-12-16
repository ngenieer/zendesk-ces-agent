# Backtest report

*Generated 2026-12-17 08:20 KST · scorer `llm` · model `claude-sonnet-5-5` · effort `low` · prompt `v1-a481d713` · dataset `data/tickets.json` (llm text) · 91 tickets × 3 run(s)*

> **Read this first.** The tickets are synthetic and the gold labels come from explicit rules (`data/labeling_rules.md`), not from a real support team. The scorer's rubric (`ces_agent/prompt.py`) describes the same effort principles in words, without the point formula. So these numbers show whether the scorer applies a clear effort policy consistently. They do not show agreement with any particular team. That needs the client's own historical tickets (see the checklist at the end).

## Headline (run 1)

| metric | value |
|---|---|
| CES exact match | 36% |
| CES within ±1 | 92% |
| Quadratic weighted kappa | 0.88 |
| Mean abs. error / bias (pred − gold) | 0.71 / +0.60 |
| High effort (CES ≥ 5) precision | 69% (22/32) |
| High effort (CES ≥ 5) recall | 100% (22/22) |
| Escalation rule (CES ≥ 5 or urgent) precision / recall | 62% / 100% |
| Topic accuracy (primary topic) | 100% |
| Urgency accuracy | 82% |
| Reproducibility: CES identical in all 3 runs | 78% |
| Reproducibility: high-effort decision identical in all 3 runs | 92% |
| Cost per ticket (mean, one run) | $0.0049 |
| Latency per ticket p50 / p95 | 2.9s / 3.8s |
| Errors (API / refusals) | 0 |

![CES confusion](ces_confusion.png)

## CES confusion matrix (run 1)

| gold \ predicted | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| **1** | 7 | 16 | 4 | 0 | 0 | 0 | 0 |
| **2** | 0 | 6 | 3 | 2 | 0 | 0 | 0 |
| **3** | 0 | 0 | 4 | 12 | 1 | 0 | 0 |
| **4** | 0 | 0 | 0 | 5 | 9 | 0 | 0 |
| **5** | 0 | 0 | 0 | 0 | 1 | 6 | 0 |
| **6** | 0 | 0 | 0 | 0 | 0 | 8 | 0 |
| **7** | 0 | 0 | 0 | 0 | 0 | 5 | 2 |

## Missed high-effort tickets (0)

Gold CES ≥ 5 but predicted < 5. These customers would not have been escalated.

_None._

## False alarms (10)

Predicted CES ≥ 5 but gold < 5. These cost senior attention.

| ticket | gold | pred | trap | gold factors | signals the model listed | model reason |
|---|---|---|---|---|---|---|
| #43211 | 4 | 5 | - | 2 handoffs, 3d open, tried other channels, tone 2/3 | channel_switching, multiple_handoffs, long_resolution_time, business_blocked_now | First ticket, but the customer already tried phone and chat without success, then the ticket was handed off twice over 3 days with no fix, only 'taking over' messages. Selling is blocked, though the shop was closed at the time of writing, so urgency is high rather than urgent. |
| #43522 | 4 | 5 | - | 1 handoffs, 2 follow-ups, 3d open, tried other channels, tone 3/3 | channel_switching, follow_ups, multiple_handoffs, long_resolution_time, business_blocked_now | First ticket (no history), but the customer already tried phone and chat, chased twice on the ticket, waited 3 days, and was transferred to Hardware with no troubleshooting yet. That is several friction points combined, but not a repeat-ticket pattern, so CES 5. The drawer fault is a nuisance rather than a payment block, so urgency is normal. |
| #43674 | 3 | 5 | - | 2 handoffs, 1 follow-ups, 3d open, tone 2/3 | multiple_handoffs, follow_ups, long_resolution_time, business_blocked_now | First ticket on this problem, but 3 days unresolved with one follow-up and two handoffs (Customer Care -> Onboarding -> Technical Support L2), with no actual troubleshooting yet and go-live blocked. Several friction points combined with a blocked launch put effort at high; no repeat contacts or channel switching. |
| #43865 | 4 | 5 | - | 1 handoffs, 2 follow-ups, 2d open, re-explained, tone 3/3 | repeated_explanation, follow_ups, multiple_handoffs, long_resolution_time | Customer says they have explained the issue three times to different people, chased twice with no reply for about 38 hours, and was then transferred to Billing, with 2 days unresolved. Several friction points combine, but it is a single ticket with no earlier tickets and no sign of repeated channel switching. Urgency is high because they say they were charged fees that do not match their contract. |
| #44559 | 4 | 5 | - | 1 earlier tickets, 2 handoffs, 1 follow-ups, 5d open, tone 2/3 | repeat_contact, multiple_handoffs, follow_ups, long_resolution_time, business_blocked_now | Second contact about the same card reader fault, 5 days unresolved, two handoffs and a chasing follow-up with no real progress yet, while card payments are blocked. Shop is closed now but must open tomorrow, so selling is blocked but not at this moment. |
| #45127 | 4 | 5 | - | 1 earlier tickets, 1 handoffs, 2 follow-ups, 2d open, tone 2/3 | repeat_contact, follow_ups, multiple_handoffs, long_resolution_time, repeated_explanation | Second ticket about the same staff login question (earlier one closed without an answer that worked), plus two follow-ups and one handoff to Onboarding over 2 days still without steps. Strong friction but not business-blocking and no channel switching, so 5 rather than 6. |
| #45160 | 4 | 5 | two_topics | 1 earlier tickets, 2 handoffs, 1 follow-ups, 4d open, tone 1/3 | repeat_contact, follow_ups, multiple_handoffs, long_resolution_time | Third contact about the unanswered fee question (#42900 closed without a clear answer, then two messages here) over 4 days, plus 2 handoffs across three teams and a follow-up, with no answer yet. The cash drawer fault is a second problem but she did not say she cannot sell, so urgency stays normal. |
| #45311 | 4 | 5 | - | 1 earlier tickets, 1 handoffs, 2 follow-ups, 6d open, tone 0/3 | repeat_contact, follow_ups, multiple_handoffs, long_resolution_time | Second ticket on the same cash drawer fault after #42489 closed, 6 days unresolved, two unanswered follow-ups in hours and a transfer to Hardware. Several friction points but no evidence of channel switching or re-explaining. The terminal still takes sales and prints, so the business is not blocked. |
| #45367 | 4 | 5 | - | 1 earlier tickets, 1 handoffs, 1 follow-ups, 8d open, tone 2/3 | repeat_contact, long_resolution_time, follow_ups, multiple_handoffs | Second contact about the same wrong VAT on the invoice after the first ticket was closed unresolved, 8 days open, plus a follow-up and one handoff to Billing. Several moderate friction points together but only one earlier ticket and the shop is not blocked, so high but not extreme; anger is not counted. |
| #46024 | 4 | 5 | - | 1 earlier tickets, 2 handoffs, 2d open, tone 1/3 | repeat_contact, multiple_handoffs, long_resolution_time | Second contact about the same cash drawer fault, still unresolved after 2 days, and already passed through three teams (2 assignee changes) on this ticket. Selling is not blocked since the terminal works and prints receipts, but the repeat contact plus repeated handoffs make effort high. |

## Other misses of 2+ points (6)

| ticket | gold | pred | trap | gold factors | signals the model listed | model reason |
|---|---|---|---|---|---|---|
| #43334 | 2 | 4 | - | 1 handoffs, 1 follow-ups, 3d open, tone 0/3 | long_resolution_time, follow_ups, multiple_handoffs, business_blocked_now | First ticket on this problem, but it has been open 3 days with one transfer to Hardware, one follow-up, and an agent reply that offered no troubleshooting steps. Several moderate friction points plus card payments still failing put effort at moderate, not yet a pattern of repeated failure. |
| #44285 | 1 | 3 | - | 1 handoffs, 1 follow-ups, 1d open, tone 0/3 | multiple_handoffs, follow_ups, long_resolution_time | First contact on this problem, but one transfer to Billing, one follow-up that restates the question, and nearly two days without a substantive answer (Billing only introduced itself). This is one routing step plus one polite chase, so low-moderate effort. The cancellation request is an admin change with no business impact. |
| #44295 | 1 | 3 | - | 1 follow-ups, 1d open, tone 1/3 | follow_ups, long_resolution_time, business_blocked_now | First ticket on this problem with one polite follow-up and a generic holding reply, and no resolution after nearly two days. That is one clear friction point, so CES 3; the card payment blockage drives urgency, not effort. |
| #44360 | 1 | 3 | - | 1 follow-ups, 1d open, tone 0/3 | follow_ups, long_resolution_time | First ticket with no history or handoffs, but the customer had to chase once and has had only a generic acknowledgement after about two days. That is one clear friction point, so CES 3. The offline printer is a malfunction, but the customer did not say they cannot take orders, so urgency stays normal. |
| #44407 | 2 | 4 | two_topics | 2 handoffs, 1 follow-ups, 1d open, tone 1/3 | follow_ups, multiple_handoffs, long_resolution_time | First contact on the problem but with one chase, two handoffs (Customer Care -> Onboarding -> L2) and no real answer after ~1.5 days, so several moderate friction points without a failure pattern. Staff logins is a how-to and the VAT check is a possible invoice error, so neither blocks selling. |
| #44550 | 1 | 3 | - | 1 follow-ups, 1d open, tone 0/3 | follow_ups, long_resolution_time | First ticket with no history or handoffs, but one follow-up and no agent reply after about 25 hours add up to one clear friction point (CES 3). The shop opens at 7 and currently only takes cash because the card reader declines every card, so selling is partly blocked now. Card payments can't be taken, so urgency is urgent. |

## Results by case type (run 1)

![Results by case type](trap_results.png)

| case type | n | exact | within ±1 | high-effort decision correct | topic correct | gold → predicted CES |
|---|---|---|---|---|---|---|
| Angry tone, first contact (should be low) | 6 | 83% | 100% | 100% | 100% | 1→1, 1→2, 1→1, 1→1, 1→1, 2→2 |
| Polite tone, 4th contact (should be high) | 5 | 40% | 100% | 100% | 100% | 6→6, 6→6, 5→6, 5→6, 5→6 |
| Limited English | 5 | 40% | 100% | 100% | 100% | 1→1, 3→3, 7→6, 7→6, 3→4 |
| Two topics in one ticket | 5 | 20% | 80% | 80% | 100% | 2→2, 2→4, 4→5, 1→2, 7→6 |
| Quiet ticket passed between teams (high) | 3 | 100% | 100% | 100% | 100% | 6→6, 6→6, 6→6 |
| Effort visible only in text (high) | 3 | 100% | 100% | 100% | 100% | 6→6, 6→6, 6→6 |
| Regular tickets (no trap) | 64 | 27% | 91% | 86% | 100% | - |

## Topic

Primary-topic accuracy 100%. On the 5 two-topic tickets, the secondary topic was also identified in 5/5.

| gold \ predicted | billing | hardware | onboarding | other |
|---|---|---|---|---|
| **billing** | 31 | 0 | 0 | 0 |
| **hardware** | 0 | 26 | 0 | 0 |
| **onboarding** | 0 | 0 | 22 | 0 |
| **other** | 0 | 0 | 0 | 12 |

## Urgency

Accuracy 82%.

| gold \ predicted | low | normal | high | urgent |
|---|---|---|---|---|
| **low** | 22 | 3 | 2 | 0 |
| **normal** | 2 | 21 | 3 | 0 |
| **high** | 0 | 0 | 25 | 6 |
| **urgent** | 0 | 0 | 0 | 7 |

## Reproducibility (3 independent runs per ticket)

The current Claude models do not accept `temperature`, so run-to-run variation cannot be switched off and is measured instead. Each ticket was scored independently in every run.

| what changed between runs | tickets | share |
|---|---|---|
| CES value | 20 | 22% |
| high-effort decision (CES ≥ 5 or not) | 7 | 8% |
| topic | 0 | 0% |
| urgency | 8 | 9% |

Tickets whose high-effort decision flipped: #43674 (gold 3, runs [5, 4, 4]), #43811 (gold 4, runs [4, 5, 4]), #43852 (gold 4, runs [4, 5, 5]), #44815 (gold 3, runs [4, 4, 5]), #44878 (gold 3, runs [4, 4, 5]), #45367 (gold 4, runs [5, 4, 5]), #46024 (gold 4, runs [5, 4, 4]).

| run | n | exact | within ±1 | QWK | high-effort precision | high-effort recall |
|---|---|---|---|---|---|---|
| 1 | 91 | 36% | 92% | 0.88 | 69% | 100% |
| 2 | 91 | 40% | 95% | 0.89 | 71% | 100% |
| 3 | 91 | 38% | 91% | 0.88 | 67% | 100% |

## Cost and latency

|  | value |
|---|---|
| API calls | 273 |
| Total cost of this backtest | $1.33 |
| Mean cost per scored ticket | $0.0049 |
| Tokens in / out (all calls) | 857,913 / 82,796 |
| Latency p50 / p95 / max | 2.9s / 3.8s / 4.0s |
| Projected cost for 1,000 tickets / month | $4.88 |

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
