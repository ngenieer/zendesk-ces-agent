"""Review page: see the agent's latest decisions, correct a score, export the corrections.

    python -m ces_agent.review --zendesk real            # http://127.0.0.1:8765
    python -m ces_agent.review --zendesk real --backfill # first run: load tickets scored before this page existed

Binds to 127.0.0.1 only. There is NO login: this is a demo. In production put it behind the
company's SSO (or at least an authenticating reverse proxy) and record the reviewer from the
session instead of a free-text field.

A correction is one field-only Zendesk update (score, topic, urgency, reason; review tag swapped
for `ces_reviewed`) plus one `human` row in the `decisions` table. It does not post to Slack.
"""

from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from .prompt import TOPICS, URGENCIES
from .store import DecisionLog
from .zendesk import ZendeskClient

CSS = """
:root { --ink:#1d2330; --muted:#5f6b7a; --line:#e3e7ee; --bg:#f6f8fb; --accent:#257de0; --warn:#b45309;
        --warnbg:#fff4e5; --ok:#15803d; }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }
header { padding:20px 28px 8px; }
h1 { font-size:20px; margin:0 0 4px; }
header p { margin:0; color:var(--muted); }
main { padding:12px 28px 40px; }
.bar { display:flex; gap:16px; align-items:center; margin:8px 0 14px; color:var(--muted); }
.bar a { color:var(--accent); text-decoration:none; font-weight:600; }
.flash { background:#e8f5ec; color:var(--ok); padding:8px 12px; border-radius:6px; margin-bottom:12px; }
.err { background:#fdecec; color:#b91c1c; padding:8px 12px; border-radius:6px; margin-bottom:12px; }
table { width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); border-radius:8px; overflow:hidden; }
th, td { padding:9px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:middle; }
th { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); background:#fbfcfe; }
tr.review td { background:var(--warnbg); }
td.num { font-variant-numeric:tabular-nums; font-weight:700; font-size:16px; }
a.t { color:var(--accent); font-weight:600; text-decoration:none; }
.chip { display:inline-block; font-size:11px; padding:1px 7px; border-radius:10px; margin-right:4px; border:1px solid var(--line); }
.chip.review { color:var(--warn); border-color:#f3c98b; background:#fff; }
.chip.esc { color:#fff; background:var(--accent); border-color:var(--accent); }
.chip.human { color:var(--ok); border-color:#9bd3ae; }
.reason { color:var(--muted); max-width:380px; font-size:12px; }
.reason div { display:-webkit-box; -webkit-line-clamp:3; line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
.reason div:hover { -webkit-line-clamp:unset; line-clamp:unset; overflow:visible; }
form.fix { display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
form.fix select, form.fix input[type=text] { font:inherit; padding:4px 6px; border:1px solid #cdd4de; border-radius:5px; background:#fff; }
form.fix input[type=text] { width:200px; }
form.fix button { font:inherit; padding:4px 10px; border-radius:5px; border:1px solid var(--accent); background:var(--accent); color:#fff; cursor:pointer; }
footer { color:var(--muted); font-size:12px; margin-top:14px; }
"""


def _options(values, current) -> str:
    return "".join(f'<option value="{escape(str(v))}"{" selected" if str(v) == str(current) else ""}>{escape(str(v))}</option>'
                   for v in values)


def render_page(rows: list[dict], url_for, flash: str = "", error: str = "") -> str:
    rows = sorted(rows, key=lambda r: (not r["needs_review"], -r["id"]))  # review queue first
    body = []
    for r in rows:
        tid = r["ticket_id"]
        chips = ("<span class='chip review'>needs review</span>" if r["needs_review"] else "") + \
                ("<span class='chip esc'>escalated</span>" if r["escalated"] else "") + \
                ("<span class='chip human'>corrected</span>" if r["source"] == "human" else "")
        reason = escape(r["reason"] or "")
        body.append(f"""<tr class="{'review' if r['needs_review'] else ''}">
<td><a class="t" href="{escape(url_for(tid))}" target="_blank" rel="noopener">#{tid}</a></td>
<td class="num">{r['ces'] if r['ces'] is not None else '–'}</td>
<td>{escape(r['topic'] or '–')}</td><td>{escape(r['urgency'] or '–')}</td>
<td>{chips}</td><td class="reason"><div title="{reason}">{reason}</div></td>
<td><form class="fix" method="post" action="/tickets/{tid}/correct">
<select name="ces" aria-label="CES">{_options(range(1, 8), r['ces'])}</select>
<select name="topic" aria-label="Topic">{_options(TOPICS, r['topic'])}</select>
<select name="urgency" aria-label="Urgency">{_options(URGENCIES, r['urgency'])}</select>
<input type="text" name="note" required minlength="3" placeholder="Why? (required)" aria-label="Reason for the change">
<input type="text" name="reviewer" placeholder="Your name" aria-label="Reviewer" style="width:110px">
<button type="submit">Save</button></form></td></tr>""")
    n_review = sum(1 for r in rows if r["needs_review"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>CES review</title><style>{CSS}</style></head>
<body><header><h1>CES review</h1>
<p>Latest decision per ticket. Tickets that need review are listed first. Saving writes the score, topic and urgency to Zendesk (one field-only update) and logs the change.</p></header>
<main>{f'<div class="flash">{escape(flash)}</div>' if flash else ''}{f'<div class="err">{escape(error)}</div>' if error else ''}
<div class="bar"><span>{len(rows)} tickets · {n_review} need review</span><a href="/corrections.csv">Export corrections (CSV)</a></div>
<table><thead><tr><th>Ticket</th><th>CES</th><th>Topic</th><th>Urgency</th><th>Flags</th><th>Reason / note</th><th>Correct</th></tr></thead>
<tbody>{''.join(body) or '<tr><td colspan="7">No decisions yet.</td></tr>'}</tbody></table>
<footer>Demo: no login. Production needs SSO in front of this page. Corrections do not post to Slack.</footer>
</main></body></html>"""


def create_app(zd: ZendeskClient, decisions: DecisionLog) -> FastAPI:
    app = FastAPI(title="CES review", docs_url=None, redoc_url=None)

    @app.get("/", response_class=HTMLResponse)
    def index(ok: int | None = None, error: str = "") -> str:
        flash = f"Saved. Ticket #{ok} updated in Zendesk." if ok else ""
        return render_page(decisions.current(), zd.ticket_url, flash, error)

    @app.post("/tickets/{ticket_id}/correct")
    def correct(ticket_id: int, ces: int = Form(...), topic: str = Form(...), urgency: str = Form(...),
                note: str = Form(...), reviewer: str = Form("")):
        if ces not in range(1, 8) or topic not in TOPICS or urgency not in URGENCIES or len(note.strip()) < 3:
            raise HTTPException(422, "invalid correction")
        previous = decisions.latest(ticket_id)
        if previous is None:
            raise HTTPException(404, "no decision for this ticket")
        try:
            zd.write_correction(ticket_id, ces, topic, urgency, note)
        except Exception as e:  # show the Zendesk error, keep the log unchanged
            return RedirectResponse(f"/?error=Zendesk update failed for %23{ticket_id}: {type(e).__name__}", 303)
        decisions.record_correction(ticket_id, ces, topic, urgency, note.strip(), previous, reviewer.strip())
        return RedirectResponse(f"/?ok={ticket_id}", 303)

    @app.get("/corrections.csv")
    def export() -> PlainTextResponse:
        return PlainTextResponse(decisions.corrections_csv(), media_type="text/csv",
                                 headers={"Content-Disposition": "attachment; filename=ces_corrections.csv"})

    return app


def backfill(zd, decisions: DecisionLog, state_path: Path) -> int:
    """Load tickets the agent scored before the decisions table existed (state file + reason field; read-only)."""
    from .notify import alert_from_zendesk

    if not state_path.exists():
        return 0
    n = 0
    for tid, s in json.loads(state_path.read_text()).items():
        if decisions.latest(int(tid)):
            continue
        alert, d = alert_from_zendesk(zd, int(tid))
        decisions._insert(ticket_id=int(tid), source="agent", ces=s["ces"], topic=s["topic"], urgency=s["urgency"],
                          needs_review=int(s["needs_review"]), escalated=int(s["escalated"]), reason=alert.reason,
                          model=s.get("model"), prompt_version=s.get("prompt_version"), created_at=s["at"])
        n += 1
    return n


def main(argv: list[str] | None = None) -> None:
    import uvicorn
    from dotenv import load_dotenv

    from .zendesk import make_zendesk

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zendesk", choices=["fake", "real"], default="real")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--backfill", action="store_true")
    args = ap.parse_args(argv)
    load_dotenv(".env")
    if args.zendesk == "real":
        zd, decisions = make_zendesk("real"), DecisionLog()
    else:
        zd, decisions = make_zendesk("fake", state_path="data/.fake_zendesk_state.json"), DecisionLog("data/ces_agent_fake.sqlite3")
    if args.backfill:
        print(f"backfilled {backfill(zd, decisions, Path(f'data/.agent_state_{args.zendesk}.json'))} tickets")
    uvicorn.run(create_app(zd, decisions), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
