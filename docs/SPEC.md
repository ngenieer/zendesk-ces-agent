# Specification: Customer Effort agent for Zendesk

This document records what the agent is meant to do, how it was designed, and which decisions
changed once it ran against a live Zendesk account. The README covers how to run it.

## 1. Problem

The client sells POS terminals and ordering software to cafés and bakeries. All support runs
through Zendesk: email, chat and phone tickets. The team works in Slack, with channels for billing,
hardware and onboarding.

Tickets land in one queue and are handled roughly in order. Some customers have already contacted
support for the third time. Some tickets have been passed between agents several times. Some shops
are blocked during opening hours. These tickets look ordinary in the queue, so senior staff find
out late. A CES survey is no help here, because it arrives after the ticket is closed.

The goal is to estimate **customer effort while the ticket is still open**, and to put
high-effort tickets in front of the right people.

## 2. Scope

In scope:

1. **Read** new and updated tickets together with the customer's history. Classify the topic and
   urgency, estimate a Customer Effort Score (CES 1-7, where 7 is the highest effort), and give a
   short reason.
2. **Write** the score and classification back to the ticket, where agents can see them.
3. **Escalate** high-effort tickets to the right Slack channel, with a link and a short summary.
4. **Correct and review:** a simple way for support leads to fix a score or classification, and a
   log of every decision and correction.
5. **Validate** before going live: a backtest on a batch of historical tickets, compared with the
   team's own judgement.

Out of scope: drafting replies to customers and editing help-center content.

Two questions must have clear answers: how scores stay consistent, and what must be checked
before the agent is trusted in production.

## 3. Technical direction

* Python 3.12, FastAPI, SQLite, the Claude API, and Slack Incoming Webhooks.
* Every external service sits behind an adapter. **The fake adapters are the default**, so the
  whole system runs locally with no accounts:
  * `ZendeskClient`: `FakeZendesk` (a JSON file) and `RealZendesk` (REST API v2).
  * Notifier: `ConsoleNotifier` (the default) and `SlackWebhookNotifier`.
  * `.env` chooses between them. Tests and the backtest run without API keys: the stub scorer, or
    recorded model responses.

## 4. Design by component

### 4.1 Synthetic dataset: the answers must not come from an LLM

* `data/scenarios.yaml` defines scenario archetypes by their **effort factors**: prior contacts,
  handoffs, follow-ups, resolution delay, channel switches, repeated explanations, an outage during
  opening hours, and emotional intensity.
* The expected CES, topic and urgency are **computed from these factors by fixed rules**, which are
  written down in `data/labeling_rules.md`. The ticket text may be written by an LLM, but the
  labels never are.
* The dataset has 91 tickets. About a quarter are high effort. It includes trap cases:
  * angry but first contact (low effort)
  * polite but fourth contact (high effort)
  * limited English
  * two topics in one ticket
  * high effort that shows only in the handoff history, or only in the text
* Requesters use `example.com` addresses. Template text and LLM text are produced from the same
  structural random stream, so both versions carry identical labels.
* **Limitation:** the expected answers are synthetic labels from rules, not a real support
  team's judgement. They test whether the model applies a rubric, not whether the rubric matches
  the client.

### 4.2 Scoring core and consistency

* A fixed rubric in the system prompt: a definition for each score, anchor examples, and
  topic and urgency rules. Every result carries the prompt version, a hash of the exact input, and
  the model id.
* **Structured output:** a JSON schema with enums. The model lists `effort_signals` (each with
  evidence) before it gives the score, and the score must follow from those signals.
* **Facts that can be counted are computed by code**, not by the model, and given to it as input:
  prior tickets in the last 30 days, handoffs, follow-ups, days open, and hours since the last agent
  reply. A group change counts as a handoff. The first routing does not.
* **Reproducibility is measured, not assumed:** every ticket is scored 3 times. See §6.
* The review band: when the CES is 4 or 5, or the model's confidence is low, the ticket is flagged
  `needs_review`. The backtest showed that this is where repeated runs disagree.

### 4.3 Writing back to the ticket

* Four custom fields: `CES score` (integer), `CES topic` and `CES urgency` (dropdowns), and
  `CES reason` (multi-line text, agents only), plus the tags `ces_needs_review` and `ces_escalated`.
* All of it goes in **one field-only update**, so one audit holds the whole decision. No comment is
  written (see §7).
* **Loop guard:** the agent's own update is itself a "ticket updated" event. The agent scores
  again only when the customer's comments or the event-driven facts change, so its own write
  never triggers another score.

### 4.4 Escalation

* Escalate when CES ≥ 5 or urgency is `urgent`. A failed score is never escalated; it goes to
  manual review instead.
* Each topic has its own webhook. `other` uses a default webhook, or onboarding if there is none.
  If a team's webhook is missing, the alert is logged as failed. It is never posted to another
  team's channel.
* The message (Slack Block Kit) holds the score, topic and urgency, the one-line reason, up to three
  effort signals, the ticket link as text and as a button, and a "Needs review" mark for scores in
  the review band. It never holds the requester's name or email.
* **Dedupe:** a ticket is posted the first time it is escalated, and again only if its score goes up.
  Every attempt is a row in the SQLite `alerts` table.
* A `POST /webhooks/zendesk` endpoint with signature check is planned but **not built yet**. The
  agent polls the Zendesk search API instead.

### 4.5 Review page and decision log

* One server-rendered FastAPI page. It shows the latest decision per ticket, with tickets that need
  review first. A lead corrects CES, topic and urgency, and must give a reason.
* A correction is one field-only Zendesk update and one row in the SQLite `decisions` table, which
  keeps the original values, the new values, the reviewer and the time. Every agent score is
  logged there as well, with the model and prompt version.
* Corrections can be exported as CSV. That export is the raw material for the next rubric
  revision.
* The page binds to 127.0.0.1 and has no login. Production needs SSO in front of it.

## 5. Not yet built

* The `POST /webhooks/zendesk` endpoint and Zendesk triggers. The agent uses polling today.
* A `make demo` script that runs the whole flow on fake tickets.
* Prompt tuning for failure F1, and a comparison with a cheaper model. Both are on hold until
  the client's own tickets are available.

## 6. Backtest metrics

`python -m ces_agent.backtest data/tickets.json` writes `reports/backtest.md` and the charts.

* CES: exact match, within ±1, quadratic weighted kappa, and bias.
* High effort (CES ≥ 5): precision and recall. **Missed high-effort tickets are listed one by
  one**, because they are the customers this project exists for.
* Topic accuracy and the urgency confusion matrix.
* Reproducibility: 3 runs per ticket, and the share whose score or escalation decision changed.
* Results for each trap type.
* Cost and latency per ticket.
* A pre-production checklist: shadow-mode period, alert thresholds, and monitoring the leads'
  correction rate.

Failures are recorded by type. The prompt is never tuned against the test set: a change has to
name the failure type it addresses, and it is checked on a separate development set.

## 7. Design changes during implementation

| Planned | Changed to | Why |
|---|---|---|
| `temperature: 0` for consistency | Fixed rubric, structured output, and **measured** reproducibility (3 runs per ticket); a review band for CES 4-5 | The current model rejects `temperature`. Forced `tool_choice` is also rejected, so structured outputs are used instead. Agreement across runs is reported rather than assumed. |
| Reason written as an **internal note** | Reason written to a **`CES reason` field**, in one field-only update | On the live account, a comment on an unassigned ticket assigned the ticket to the API user and moved it to that user's default group, even with `assignee_id: null`. A note followed by an undo would race with people assigning tickets, and would add exactly the assignment churn the client wants less of. |
| (none) | A second agent seat on the trial account | Zendesk's single-agent rule assigns every ticket to the only agent, even on a field-only update. With two agents, field-only updates caused 0 assignee or group changes, verified in the audits. |
| API token authentication | **OAuth client credentials**, with scope `read write`; API token kept as a fallback | The trial account could not issue API tokens. A token requested with no scope is issued but has no permissions (every call returns 403). The requested scope must lie within the client's allowed scopes. |
| Score again on any ticket update | Score again only when comments or **event-driven facts** change | Including "days open" in the signature made the agent score and write again every day. Time passing alone no longer counts. Trade-off: a ticket nobody touches keeps its score, so a separate daily sweep is the follow-up. |
| `additional_tags` on the update | The full `tags` list | Zendesk drops `additional_tags` when the same update sets dropdown (tagger) fields. |
| Slack bot token | Incoming Webhooks, one per channel | No app scopes are needed, and each channel's webhook can be revoked on its own. |

## 8. Known limitations

* The labels are synthetic and come from rules. Real tickets, and the leads' corrections from
  shadow mode, must recalibrate the rubric and the review band before anyone relies on the scores.
* A correction can be overwritten. When new activity arrives on a ticket a lead has corrected,
  the agent scores it again and overwrites the fields. The correction stays in the log. The fix is
  to keep a corrected ticket pinned until a lead releases it.
* The model scores mid-range tickets about one point too high (failure F2 in the backtest
  notes). Its precision on high effort is lower than its recall.
