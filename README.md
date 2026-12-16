# Zendesk CES Agent

Work in progress. This agent scores Customer Effort (CES 1-7), topic and urgency on Zendesk tickets,
writes the result back to the ticket, and escalates high-effort tickets to Slack.

* Dataset and labelling rules: `data/labeling_rules.md`
* Latest backtest: `reports/backtest.md` (notes: `reports/backtest_notes.md`)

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
