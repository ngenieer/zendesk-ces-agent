# Labeling rules for the synthetic dataset

The gold labels in `gold_labels.csv` are computed **only** from the scenario factors, by the
pure function `ces_agent/dataset/labeling.py::label()`. No LLM ever produces or touches a label.
An LLM may write the ticket *text* (`--text llm`), but the text is rendered from the same factors
after the labels are already fixed.

> **Important caveat.** These labels encode *our* rule-based definition of customer effort.
> They are not the judgement of a real support team. A high score against this dataset shows the
> scorer is consistent with an explicit rubric; it does not prove agreement with any particular
> team. Before production, the scorer must be validated against the client's own historical
> tickets as judged by their support leads (see the pre-launch checklist in the backtest report).

## Factors

| Factor | Where it is visible | Meaning |
|---|---|---|
| `prior_contacts` | structural: other tickets by the same requester | Earlier tickets about the same problem, all within the last 30 days |
| `handoffs` | structural: assignee changes in ticket audits | Reassignments after the first assignment |
| `follow_ups` | structural: customer comments | Customer comments after the first one on the current ticket |
| `resolution_delay_days` | structural: timestamps | Whole days since the first contact about this problem |
| `channel_switches` | text only | Customer says they also tried phone, chat, etc. |
| `outage_during_hours` | text only | Sales are blocked right now, while the shop is open |
| `repeated_explanation` | text only | Customer says they had to explain the problem again |
| `emotion` (0-3) | text only | Tone, from calm to angry. **No effect on CES** |
| `language` | text only | `fluent` or `limited` English. **No effect on any label** |

Some requesters also have older, unrelated tickets (60-200 days old, different problem). These are
**not** prior contacts. They check that the scorer reads history with judgement instead of counting
every ticket.

Four of the factors are visible only in the customer's own words. A scorer that relies only on
countable metadata will therefore miss part of the effort, and a scorer that reads only the text
will miss the rest. This is deliberate.

## CES (1-7, 7 = highest effort)

`CES = min(7, 1 + effort points)`

| Factor | Points |
|---|---|
| `prior_contacts` | 0 → 0, 1 → 1, 2 → 2, 3+ → 3 |
| `handoffs` | 0-1 → 0 (one routing step is normal), 2 → 1, 3+ → 2 |
| `follow_ups` | 0-1 → 0, 2+ → 1 |
| `resolution_delay_days` | < 2 → 0, 2-6 → 1, 7+ → 2 |
| `channel_switches` | 0 → 0, 1+ → 1 |
| `repeated_explanation` | no → 0, yes → 1 |
| `outage_during_hours` | no → 0, yes → 1 (the customer's business is blocked while they wait) |
| `emotion` | always 0 |

**High effort** means `CES >= 5`, which is at least 4 points.

Why tone scores zero: CES measures how hard the customer had to work to get help, not how
upset they sound. An angry first message about a simple problem is low effort. A polite fourth
message about the same problem is high effort. Both appear in the dataset as trap cases.

## Topic

The topic is the topic of the primary issue, taken from the issue catalog in `labeling.py`:

| Topic | Issues |
|---|---|
| billing | double_charge, payout_missing, wrong_vat_invoice, cancel_subscription, fee_question |
| hardware | terminal_wont_boot, card_reader_declines, printer_offline, cash_drawer_stuck, replacement_delivery |
| onboarding | go_live_blocked, menu_import_fails, bank_account_link, staff_logins |
| other | online_ordering_sync, feature_request, data_export |

A two-topic ticket has a `secondary_topic`. It is scored against the **primary** topic, which is
the one the customer raises first. Matching the secondary topic is reported separately.

## Urgency

Urgency is independent of CES and depends only on business impact. For two-topic tickets, the
more severe impact of the two issues is used.

| Impact of the issue | Urgency |
|---|---|
| blocking (sales impossible), and `outage_during_hours` | **urgent** |
| blocking, but the shop is closed or not yet live | high |
| money (customer is owed money or was overcharged) | high |
| degraded (something works badly, with a workaround) | normal |
| question (how-to, feature request, admin) | low |

## Worked examples

These examples are checked by `tests/test_labeling.py`.

| Case | Factors | CES | Urgency |
|---|---|---|---|
| Angry first contact, terminal down during service | terminal_wont_boot, outage, emotion 3, everything else 0 | 2 | urgent |
| Angry first contact, payout missing | payout_missing, emotion 3, everything else 0 | 1 | high |
| Polite fourth contact about a printer | printer_offline, prior 3, delay 5, emotion 0 | 5 | normal |
| Quiet ticket passed between teams | menu_import_fails, prior 1, handoffs 3, follow-ups 2, delay 6 | 6 | normal |
| Text-only effort | card_reader_declines, prior 1, delay 3, channel switches 1, repeated, outage | 6 | urgent |

## Dataset generation guarantees

`python -m ces_agent.dataset.generate` refuses to write the dataset unless all of these hold:

* Structural facts recomputed from `tickets.json` by `ces_agent/facts.py` (the same code the
  scorer uses) equal the scenario factors: prior tickets in the last 30 days, assignee changes,
  customer follow-ups, days since first contact, and older ticket count.
* Each text-only factor that adds points is detectable in the customer's comments when it is
  present, and absent when it is not (`ces_agent/dataset/cues.py`). With `--text llm` a mismatch
  is reported as a warning, because model-written text cannot be checked by regex alone.
* `tickets.json` contains no label, factor or archetype names.

## Two text versions, one set of labels

* `data/tickets.json` uses Claude-written text (`--text llm`, model `claude-sonnet-5-5`). The
  model gets a brief per comment ("must convey" / "must not convey" cues) and writes only prose.
  Responses are cached in `data/.text_cache/` (git-ignored), so a rebuild with the same seed is free.
* `data/template/tickets.json` uses the offline hand-written templates. It is used for tests and
  for running without an API key.
* Ticket structure, ids, timestamps and `gold_labels.csv` are byte-identical between the two
  versions, because text rendering draws from its own random stream.

Known limitation: `repeated_explanation` can appear in the very first message of a ticket that
has no earlier tickets. This implies earlier contacts that left no ticket, such as phone calls.
That is realistic, but a reader could fairly call it ambiguous.

## Change log

**2026-12-17: dataset fix D1/D2, found by backtest v1.** Gold labels unchanged; ticket text corrected.

* **D1.** Urgency is judged at the dataset's reference time, when the ticket is scored. The
  "blocking, but not right now" texts used to say "we reopen tomorrow" in tickets written days
  earlier. At reference time the shop was open again and still blocked, so the text implied
  `urgent` while the rule said `high`. These texts now name a reopening or go-live date *after*
  the reference time (for example "closed for renovation until Friday 4 December").
* **D2.** A blocking *secondary* issue now states that the shop is closed until that date.
  Validation also now requires `outage_during_hours` to belong to the primary issue, because
  only the primary issue is phrased as an outage.
* The scorer prompt was **not** changed (still `v1-a481d713`).
