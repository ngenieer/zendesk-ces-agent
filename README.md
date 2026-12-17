# Zendesk CES Agent

Work in progress. This agent scores Customer Effort (CES 1-7), topic and urgency on Zendesk tickets,
writes the result back to the ticket, and escalates high-effort tickets to Slack.

* Dataset and labelling rules: `data/labeling_rules.md`
* Latest backtest: `reports/backtest.md` (notes: `reports/backtest_notes.md`)

## Demo results

**Backtest on 91 synthetic tickets**, Claude Sonnet, 3 runs each, prompt `v1-a481d713`. The
expected answers are **synthetic labels computed by rules** (`data/labeling_rules.md`), not
judgements by a real support team.

* CES within ±1 of the label: 93%. Quadratic weighted kappa: 0.88.
* High-effort recall: 100%. Precision: 69%.
* Topic: 100%. Urgency: 86%.
* Same escalation decision across runs: 97%.

Full report: `reports/backtest.md`.

![CES confusion matrix](docs/ces_confusion.png)
![Results on trap tickets](docs/trap_results.png)

**Live Zendesk run on 19 tickets** loaded through the API into a trial account (14 of them are
trap cases):

* exact CES: 14/19, within ±1: 17/19
* high-effort recall: 9/9, false alarms: 0
* topic: 19/19, urgency: 19/19

Every write was a single field-only update: 0 assignee or group changes, 0 comments, 0
notifications.

![Zendesk ticket with the four CES fields](docs/zendesk-ticket.png)
*Ticket #8 in Zendesk: CES score, topic, urgency and reason, written by the agent as fields.*

![Slack alerts in the hardware channel](docs/slack-hardware.png)
*Three escalations routed to the hardware channel, each with the reason, up to three effort signals and a link to the ticket.*

![Review page](docs/review-page.png)
*Review page: tickets that need review come first. A lead corrects a score with a reason, and the
correction is written to Zendesk and logged.*

## Consistency design

The same ticket should get the same score, and two similar tickets should get similar scores.

1. **A fixed rubric in the prompt.** `ces_agent/prompt.py` defines every CES level, the rules
   ("tone is not effort", "one transfer is normal") and invented anchor examples. The rubric
   text and the output schema are hashed into a `prompt_version`, which is stored with every
   decision. A wording change is a new version and needs a new backtest.
2. **Signals before the score.** The output schema puts `effort_signals` (type plus evidence)
   before `ces`, so the score has to follow from evidence a support lead can check.
3. **Facts are computed by code.** Prior tickets in the last 30 days, reassignments,
   follow-ups, days open and hours since the last agent reply are computed in
   `ces_agent/facts.py` and given to the model as exact numbers. The model judges, but it
   does not count.
4. **Schema-enforced output.** Responses use structured outputs (`output_config.format` with a
   JSON schema). Enums fix the allowed values of CES, topic, urgency and signal types.
5. **Provenance on every result.** The stored record holds the model id the API reports, the
   prompt version, a hash of the exact input, token usage, cost and latency.

### Model constraints, and what we do instead

* **No `temperature` setting.** Current Claude models (for example `claude-sonnet-5-5`) reject
  non-default sampling parameters. Run-to-run variation therefore cannot be switched off with a
  knob. It is **measured** instead: the backtest scores every ticket 3 times independently and
  reports how often the CES value and the escalation decision change. Variation is kept low by
  the fixed rubric, the code-computed facts and the narrow output schema, not by sampling settings.
* **No forced `tool_choice`.** Forcing a tool call returns an error on these models.
  Structured outputs give the same guarantee of valid JSON without a tool call.
* **No silent model fallback.** A refusal or API error is stored as an error and the ticket is
  flagged for manual review. Retrying on a different model would mix two scoring behaviours in
  one queue.

### The review band (CES 4-5)

Measured variation is not spread evenly. It clusters at the escalation threshold. In two Sonnet
backtests (546 assessments in total):

* every ticket whose escalation decision changed between runs had predictions of only 4 and 5;
* 58 of the 60 wrong escalation decisions were predictions of 5 (the other 2 were 6);
* no prediction of 4 or lower missed a high-effort ticket.

So a score of 4 or 5, or a `low` confidence, sets `needs_review` (`ces_agent/decision.py`):

| Score | Slack alert | Ticket |
|---|---|---|
| CES ≥ 6, or urgent | yes | fields + internal note |
| CES 5 | yes, marked "please check" | fields + note + tag `ces_needs_review` |
| CES 4 | no | fields + note + tag `ces_needs_review`, so it shows in the lead's review view |
| CES ≤ 3 | no | fields + note |

In the backtests the flag covered about a third of tickets, every decision flip, and 58 of the 60
wrong escalation decisions. The other 2 were predictions of 6 on gold-4 tickets: an alert the
lead can dismiss, not a missed customer. The band was chosen from the same synthetic data it is evaluated on. Its width must be
checked again on the client's tickets during shadow mode.

## Zendesk authentication

The default is a **confidential OAuth client with the client-credentials grant**: no user password
or long-lived API token sits in the config.

1. Admin Center > Apps and integrations > APIs > OAuth clients > Add client.
   Client kind: Confidential. Grant type: Client credentials. Scopes: leave the list empty (all
   scopes allowed) or make sure it includes `read` and `write`.
2. Put `ZENDESK_SUBDOMAIN`, `ZENDESK_OAUTH_CLIENT_ID` and `ZENDESK_OAUTH_CLIENT_SECRET` in `.env`.

At runtime the agent posts to `https://{subdomain}.zendesk.com/oauth/tokens` with
`scope=read write` and sends the access token as `Authorization: Bearer`. The token is kept in
memory only, renewed 60 s before `expires_in` runs out, and renewed once more if the API answers
401. It is never logged.

Two things we hit while setting this up:

* The token request must name a scope. Without one, Zendesk still issues a token, but it carries
  no scopes and every API call returns 403 "missing the following required scopes".
* The requested scope must be within the client's allowed scopes. A client limited to a few
  specific scopes rejects `read write` with 400 `invalid_scope`.
  `ZENDESK_OAUTH_SCOPE` overrides the default if you need narrower scopes.

Accounts that use API tokens can leave the OAuth pair empty and set `ZENDESK_EMAIL` +
`ZENDESK_API_TOKEN` instead (basic auth as `{email}/token`).

### Zendesk behaviours found on a live account

* **Tags:** when one update sets tagger custom fields, Zendesk ignores `additional_tags` in the same
  request. The agent therefore reads the current tags and sends the full `tags` list.
* **Auto-assignment on the trial account:** see "Why a field, not a note" below.
* **Imports:** the Ticket Import API runs no triggers and rejects an `updated_at` in the future.

### Why a field, not a note

The agent writes its reason to a **"CES reason" field** (multi-line, agents only), not to an
internal note. Score, topic, urgency, reason and tags all go in one ticket update, and that update
has no comment.

What we saw on the live (trial) account:

1. A private note on an unassigned ticket assigned the ticket to the API user and moved it to
   that user's default group. Sending `assignee_id: null` in the same request did not stop it.
2. A note followed by an update that puts assignee and group back was rejected as a design. A
   person could assign the ticket between the two calls, and the restore would undo their work.
   The client's core problem is tickets bouncing between agents, so the agent must not add
   assignment history of its own.
3. The job only asks that the result be recorded on the ticket where agents can see it. A field
   does that, and it can be shown in views and reports, which a note cannot.

A field-only update can still be auto-assigned, and the cause is not the comment. Zendesk's
single-agent rule says: "If there's only one agent in an account, then all tickets are
automatically assigned to that agent and the agent's default group"
([native system ticket rules](https://support.zendesk.com/hc/en-us/articles/4408894213018)).

| Agents in the account | Field-only update of an unassigned ticket |
|---|---|
| 1 (fresh trial) | assigned to the API user and moved to its default group, even with `assignee_id: null` |
| 2 (second agent added) | **no** assignee or group change. The audit holds only the field and tag changes |

With two agents we re-scored and re-wrote the 19 demo tickets. The audits showed 0 assignee or
group changes, 0 comments and 0 notifications. On a single-agent trial, add a second agent before
running the agent. As a safeguard, the fact code treats every audit that changes a CES field as
the agent's own write, so routing side effects of such an audit are never counted as handoffs.

### When the agent scores again

A ticket is scored again only when its comments or its event-driven facts change: handoffs, the
customer's other tickets, follow-ups. Time passing alone does not count. Without this rule, a ticket
getting a day older would produce a new score and a new write every day.

The trade-off is that a ticket nobody touches keeps the score it had when it last changed, even
as the customer waits longer. A daily sweep of open tickets can cover that later. It would be a
deliberate, rate-limited job, not a side effect of polling.

## Slack escalation

Escalations go to Slack through **Incoming Webhooks**, one per channel. No Slack app scopes or
bot token are needed.

| Topic | `.env` key |
|---|---|
| billing | `SLACK_WEBHOOK_BILLING` |
| hardware | `SLACK_WEBHOOK_HARDWARE` |
| onboarding | `SLACK_WEBHOOK_ONBOARDING` |
| other | `SLACK_WEBHOOK_DEFAULT`, or the onboarding webhook if that is empty |

Only `other` falls back. If the billing or hardware webhook is missing, the alert is logged as
failed instead of being posted to another team's channel. Webhook URLs are secrets: they are
never printed, and errors name the `.env` key, not the URL.

**What an alert holds:**
* the CES score, topic and urgency
* the model's one-line reason
* up to three effort signals
* an "Open in Zendesk" button
* a "Needs review" mark for scores in the 4-5 band

It never holds the requester's name or email. Email addresses and phone numbers in free text are
masked as a safety net.

**When an alert is posted:** a ticket is posted the first time it is escalated, and again only if
its score goes up. Every attempt (sent, skipped, failed) is a row in the SQLite `alerts` table
(`data/ces_agent.sqlite3`), so a failed post is retried at the next scoring and the history can be
audited.

```
python -m ces_agent.agent --notify slack score 123             # score, write back, escalate
python -m ces_agent.notify send 123 --dry-run                  # preview routing + Block Kit payload
python -m ces_agent.notify send 123                            # post an already-scored ticket (reads Zendesk only)
```

## Review page and decision log

```
python -m ces_agent.review --zendesk real --backfill   # http://127.0.0.1:8765
```

* **What the page shows:** the latest decision for each ticket, with tickets that need review
  first. Each row has a link to the Zendesk ticket, CES, topic, urgency, flags and the reason.
* **Correcting a score:** set CES, topic and urgency, then write a reason, which is required.
  Saving sends **one field-only Zendesk update**: score, topic, urgency, and the reason field
  rewritten as "Corrected by a reviewer ... / Note ... / --- Agent's assessment --- ...". It also
  replaces `ces_needs_review` with `ces_reviewed`.
* **The log:** every agent score and every correction is a row in the SQLite `decisions` table.
  Rows are only added, never changed. A correction keeps the values it replaced.
  `/corrections.csv` exports all corrections, which is the raw material for tuning the rubric
  later.
* **Corrections and later scoring:** a correction does not post to Slack. It also does not make
  the agent score again, because the agent's own field writes are not "activity". The next
  customer comment or handoff does trigger a new score. That score overwrites the fields, and
  the correction stays in the log.

**Security:** the page binds to 127.0.0.1 and has **no login**. That is fine for a demo and not
for production. In production it must sit behind the company's SSO or an authenticating proxy,
and the reviewer's name must come from the session, not from a text box.
