# Zendesk CES Agent

An AI agent that reads each open Zendesk ticket together with the customer's history. It
estimates how much effort the customer has spent so far (Customer Effort Score, 1-7), classifies
the topic and urgency, and writes the result to the ticket. It posts high-effort tickets to the
right Slack channel while they can still be rescued. Support leads correct scores on a small
review page, and every score and correction is logged. A backtest harness measures accuracy,
missed high-effort tickets and run-to-run consistency before anyone relies on the scores.

It runs fully offline by default, with a fake Zendesk, console alerts and a stub scorer. It has
also run end to end against a live Zendesk trial account and a Slack workspace.

* Specification and design decisions: [`docs/SPEC.md`](docs/SPEC.md)
* Labelling rules for the synthetic dataset: [`data/labeling_rules.md`](data/labeling_rules.md)
* Backtest report: [`reports/backtest.md`](reports/backtest.md), notes in [`reports/backtest_notes.md`](reports/backtest_notes.md)

## Results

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

## Architecture

```mermaid
flowchart LR
    ZD[(Zendesk)] -- "poll: updated tickets" --> AG[agent.py<br/>loop guard]
    AG --> FX[facts.py<br/>counts history in code]
    FX --> SC[scorer.py<br/>Claude, fixed rubric,<br/>structured output]
    SC --> DC[decision.py<br/>escalate / needs review]
    DC -- "one field-only update" --> ZD
    DC -- "CES ≥ 5 or urgent" --> NT[notify.py<br/>Slack webhook per topic]
    DC --> DB[(SQLite<br/>decisions · alerts)]
    RV[review.py<br/>FastAPI page] -- correction --> ZD
    RV --> DB
    BT[backtest.py] --> SC
```

| Module | Role |
|---|---|
| `ces_agent/zendesk.py` | `ZendeskClient` interface. `FakeZendesk` (JSON file) and `RealZendesk` (REST v2, OAuth). |
| `ces_agent/facts.py` | Counts prior tickets, handoffs, follow-ups and waiting time. Skips the agent's own writes. |
| `ces_agent/prompt.py` | The rubric and the output schema. Their hash is the `prompt_version`. |
| `ces_agent/scorer.py` | `LLMScorer` (Claude), `ReplayScorer` (recorded responses), `StubScorer` (offline heuristic). |
| `ces_agent/decision.py` | Escalation threshold and the CES 4-5 review band. |
| `ces_agent/agent.py` | `score` and `poll` commands. Writes back, escalates, logs. |
| `ces_agent/notify.py` | Slack Block Kit alerts, per-topic routing, SQLite dedupe. |
| `ces_agent/review.py`, `store.py` | Review page, `decisions` table, CSV export. |
| `ces_agent/backtest.py` | Metrics, charts and the report. |
| `ces_agent/dataset/` | Synthetic tickets whose labels come from rules (see below). |

## How scores stay consistent

The same ticket should get the same score, and two similar tickets should get similar scores.

1. **A fixed rubric.** `ces_agent/prompt.py` defines every CES level, rules such as "tone is not
   effort" and "one transfer is normal", and invented anchor examples. The rubric text and the
   schema are hashed into a `prompt_version`, which is stored with every decision. A change in
   wording is a new version and needs a new backtest.
2. **Signals before the score.** The schema puts `effort_signals` (each with a type and evidence)
   before `ces`, so the score must follow from evidence a lead can check.
3. **Facts are computed by code.** Prior tickets in the last 30 days, handoffs, follow-ups, days
   open and hours since the last agent reply are computed in `facts.py` and given to the model as
   numbers. The model judges, but it does not count.
4. **Schema-enforced output.** Structured outputs use a JSON schema with enums for CES, topic,
   urgency and signal types.
5. **Provenance.** Every result stores the model id, the prompt version, a hash of the exact input,
   token usage, cost and latency.

**Model constraints:**
* Current Claude models reject `temperature`, so run-to-run variation cannot be switched off. The
  backtest **measures** it instead: every ticket is scored 3 times.
* Forced `tool_choice` is rejected too, so structured outputs are used instead.
* A refusal or API error is never silently retried on another model. The ticket goes to manual
  review instead.

### The review band (CES 4-5)

Variation between runs clusters at the escalation threshold. In two backtests (546 assessments):

* every escalation decision that changed between runs involved only scores of 4 and 5;
* 58 of the 60 wrong escalation decisions were scores of 5.

So a score of 4 or 5, or `low` confidence, sets `needs_review`:

| Score | Slack alert | Ticket |
|---|---|---|
| CES ≥ 6, or urgent | yes | fields |
| CES 5 | yes, marked "Needs review" | fields + tag `ces_needs_review` |
| CES 4 | no | fields + tag `ces_needs_review`, so the ticket appears in the lead's review queue |
| CES ≤ 3 | no | fields |

The band was chosen on the same synthetic data it is evaluated on. Its width must be checked
again on real tickets in shadow mode.

## What the live Zendesk connection taught us

These came up only against a real account. Details are in [`docs/SPEC.md`](docs/SPEC.md#7-design-changes-during-implementation).

* **OAuth scope.** With the client-credentials grant, a token requested **without** a scope is
  still issued, but every call returns 403. A scope outside the client's allowed scopes is rejected
  with 400 `invalid_scope`. The agent requests `read write`.
* **Internal notes cause auto-assignment.** A private note on an unassigned ticket assigned the
  ticket to the API user and moved it to that user's default group, even with `assignee_id: null`.
  The agent therefore writes its reason to a **`CES reason` field**, in **one field-only update**,
  and never moves a ticket out of its queue. Undoing the assignment after the note was rejected as
  a design: it would race with people assigning tickets, and add the assignment churn the client
  wants less of.
* **The single-agent rule.** On an account with only one agent, Zendesk assigns every ticket to
  that agent, even on a field-only update. With a second agent seat, field-only updates caused
  **0 assignee or group changes**, verified in the ticket audits.
* **Tags.** When an update also sets dropdown fields, Zendesk drops `additional_tags`. The agent
  sends the full `tags` list.
* **Imports.** The Ticket Import API runs no triggers, which is how the demo tickets were loaded
  without sending email. It rejects timestamps in the future.
* **Loop guard.** The agent's own update is a "ticket updated" event. A ticket is scored again
  only when its comments or event-driven facts change. Time passing alone does not count. Audits
  that change a CES field are recognised as the agent's own and never counted as handoffs.

## Running it

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest                                   # 58 tests, offline
cp .env.example .env                            # defaults: fake Zendesk, console alerts
```

**Offline, no keys:**

```bash
uv run python -m ces_agent.dataset.generate                       # regenerate the synthetic dataset
uv run python -m ces_agent.backtest data/tickets.json --mode replay \
    --record reports/runs/20261216T2341-claude-sonnet-5-5-low-v1-a481d713.jsonl  # recorded responses
uv run python -m ces_agent.agent --zendesk fake --scorer stub score 44606 44623
uv run python -m ces_agent.review --zendesk fake --backfill       # http://127.0.0.1:8765
```

**With Claude** (`ANTHROPIC_API_KEY` in `.env`):

```bash
uv run python -m ces_agent.backtest data/tickets.json --runs 3 --record reports/runs/new.jsonl
```

A full 3-run backtest on 91 tickets costs about $1.3 with Claude Sonnet (about $0.005 per ticket,
2.9 s median latency).

**Against a real Zendesk and Slack:**

```bash
uv run python -m ces_agent.agent --zendesk real --notify slack score 123 456   # score, write back, escalate
uv run python -m ces_agent.agent --zendesk real --notify slack poll --every 60
uv run python -m ces_agent.notify send 123 --dry-run                           # preview a Slack alert
uv run python -m ces_agent.review --zendesk real                               # review page
uv run python -m ces_agent.zendesk_seed --dry-run                              # plan for loading demo tickets
```

### Zendesk setup

1. Admin Center > Apps and integrations > APIs > OAuth clients > Add client. Kind:
   Confidential. Grant type: Client credentials. Scopes: empty (all allowed) or including `read`
   and `write`.
2. Set `ZENDESK_SUBDOMAIN`, `ZENDESK_OAUTH_CLIENT_ID` and `ZENDESK_OAUTH_CLIENT_SECRET` in
   `.env`. The access token is requested at runtime, kept in memory only, renewed before it
   expires and once more on a 401, and never logged. API-token accounts can set `ZENDESK_EMAIL`
   and `ZENDESK_API_TOKEN` instead.
3. The four fields (`CES score`, `CES topic`, `CES urgency`, `CES reason`) are created on first
   use, or found by title if they already exist. They are hidden from customers.
4. On a single-agent trial, add a second agent first (see above).

### Slack setup

One Incoming Webhook per channel: `SLACK_WEBHOOK_BILLING`, `SLACK_WEBHOOK_HARDWARE`,
`SLACK_WEBHOOK_ONBOARDING`, plus an optional `SLACK_WEBHOOK_DEFAULT` for the `other` topic, which
otherwise goes to onboarding.

* **Routing:** a missing team webhook fails loudly instead of posting to another team.
* **Dedupe:** a ticket is posted the first time it is escalated, and again only if its score
  goes up. Every attempt is logged in the SQLite `alerts` table.
* **Privacy:** alerts never contain the requester's name or email. Email addresses and phone
  numbers in free text are masked.
* **Secrets:** webhook URLs are never printed.

### Review page

The review page lists the latest decision per ticket, with tickets that need review first.
Run it once with `--backfill` to add tickets that were scored before the `decisions` table
existed. It reads the agent's state file and the ticket fields (it does not write to Zendesk) and
skips tickets that are already logged.

* **Correcting a score:** set CES, topic and urgency, and write a reason, which is required.
  Saving sends one field-only Zendesk update and adds a `human` row to the `decisions` table. The
  row keeps the values it replaced.
* **Export:** `/corrections.csv` exports all corrections, which feed the next rubric revision.
* **Security:** the page binds to 127.0.0.1 and **has no login**. Production needs SSO or an
  authenticating proxy in front of it, and the reviewer's name must come from the session.

## Limitations and next steps

* **The labels are synthetic.** The expected answers come from rules over scenario factors, not
  from a real support team. The backtest shows that the model applies the rubric. It does not
  show that the rubric matches the client. Next step: shadow mode on the client's tickets, using
  the leads' corrections as the real labels.
* **A correction can be overwritten.** When new activity arrives on a ticket a lead has
  corrected, the agent scores it again and overwrites the fields. The correction is kept in the
  log, but not on the ticket. Planned fix: keep a corrected ticket pinned until a lead releases
  it, or show the lead's value next to the new score.
* **Scores run high in the middle range.** The model scores mid-range tickets about one point too
  high, and its high-effort precision (69%) is below its recall (100%). Prompt changes are on hold
  until real corrections exist. They must name the failure type they address and be checked on a
  separate development set.
* **Polling, not webhooks.** The agent polls the Zendesk search API. A `POST /webhooks/zendesk`
  endpoint with signature check, and the matching trigger, are not built yet.
* **No time-based re-score.** A ticket nobody touches keeps its score while the customer waits.
  A separate daily sweep of open tickets would cover that.
* **No end-to-end demo script yet** (`make demo`).

## License

MIT. See [LICENSE](LICENSE).
