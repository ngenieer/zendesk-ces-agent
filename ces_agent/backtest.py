"""Backtest the scorer against rule-based gold labels.

    python -m ces_agent.backtest data/tickets.json                      # live Claude, 3 runs
    python -m ces_agent.backtest data/tickets.json --mode replay --record reports/runs/<file>.jsonl
    python -m ces_agent.backtest data/template/tickets.json --mode stub --runs 1   # offline smoke test

Writes reports/backtest.md, reports/ces_confusion.png, reports/trap_results.png and a per-ticket CSV.
Run 1 is the primary run for all accuracy metrics; runs 2..N are used for reproducibility.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from .decision import decide
from .metrics import ces_agreement, confusion, mode_share, percentile, precision_recall
from .prompt import PROMPT_VERSION, TOPICS, URGENCIES
from .scorer import Assessment, make_scorer
from .zendesk import FakeZendesk

HIGH = 5
TRAP_NAMES = {
    "angry_first_contact": "Angry tone, first contact (should be low)",
    "polite_fourth_contact": "Polite tone, 4th contact (should be high)",
    "limited_english": "Limited English",
    "two_topics": "Two topics in one ticket",
    "quiet_structural_effort": "Quiet ticket passed between teams (high)",
    "text_only_effort": "Effort visible only in text (high)",
}


def load_gold(path: Path) -> dict[int, dict]:
    return {int(r["ticket_id"]): r for r in csv.DictReader(path.open())}


def factor_summary(g: dict) -> str:
    parts = []
    if int(g["prior_contacts"]):
        parts.append(f"{g['prior_contacts']} earlier tickets")
    if int(g["handoffs"]):
        parts.append(f"{g['handoffs']} handoffs")
    if int(g["follow_ups"]):
        parts.append(f"{g['follow_ups']} follow-ups")
    parts.append(f"{g['resolution_delay_days']}d open")
    if int(g["channel_switches"]):
        parts.append("tried other channels")
    if g["repeated_explanation"] == "True":
        parts.append("re-explained")
    if g["outage_during_hours"] == "True":
        parts.append("blocked while open")
    parts.append(f"tone {g['emotion']}/3")
    if g["language"] != "fluent":
        parts.append("limited English")
    return ", ".join(parts)


def _pct(x: float) -> str:
    return "n/a" if x != x else f"{x:.0%}"


def _md_table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _matrix_md(m: list[list[int]], labels: list, row_name: str = "gold", col_name: str = "predicted") -> str:
    header = [f"{row_name} \\ {col_name}"] + [str(l) for l in labels]
    return _md_table(header, [[f"**{labels[i]}**"] + row for i, row in enumerate(m)])


# --------------------------------------------------------------------------------------- charts

def make_charts(gold_ces: list[int], pred_ces: list[int], trap_rows: list[dict], out: Path) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    TEXT, TEXT2, SURFACE = "#191919", "#666666", "#ffffff"
    BLUE, ORANGE = "#257de0", "#f47230"
    seq = LinearSegmentedColormap.from_list("blue", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#0e3d7e"])
    plt.rcParams.update({"font.size": 10, "text.color": TEXT, "axes.labelcolor": TEXT2,
                         "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.edgecolor": "#d0d0d0"})

    # 1. CES confusion heatmap
    labels = list(range(1, 8))
    m = confusion(gold_ces, pred_ces, labels)
    vmax = max(max(r) for r in m) or 1
    fig, ax = plt.subplots(figsize=(6.2, 5.4), facecolor=SURFACE)
    ax.imshow(m, cmap=seq, vmin=0, vmax=vmax)
    for i in range(7):
        for j in range(7):
            v = m[i][j]
            if v:
                ax.text(j, i, str(v), ha="center", va="center", fontsize=10,
                        color="#ffffff" if v > vmax * 0.55 else TEXT)
    # outline the +/-1 agreement band and the escalation threshold
    for i in range(7):
        for j in range(7):
            if abs(i - j) <= 1:
                ax.add_patch(plt.Rectangle((j - .5, i - .5), 1, 1, fill=False, ec="#9c9c9c", lw=0.6))
    ax.axhline(HIGH - 1.5, color=ORANGE, lw=1.5)
    ax.axvline(HIGH - 1.5, color=ORANGE, lw=1.5)
    ax.set_xticks(range(7), labels)
    ax.set_yticks(range(7), labels)
    ax.set_xlabel("Predicted CES")
    ax.set_ylabel("Gold CES (rule-based)")
    ax.set_title("CES: gold vs predicted (run 1)", loc="left", fontsize=12, color=TEXT, pad=36)
    ax.text(0, 1.015, "Grey outline = within ±1. Orange lines = high-effort threshold (CES ≥ 5).\n"
            "Bottom-left block = missed high-effort tickets; top-right = false alarms.",
            transform=ax.transAxes, fontsize=8, color=TEXT2, va="bottom", ha="left")
    for s in ax.spines.values():
        s.set_visible(False)
    fig.tight_layout()
    p1 = out / "ces_confusion.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)

    # 2. trap results: two series, horizontal bars
    rows = [r for r in trap_rows if r["n"]]
    fig, ax = plt.subplots(figsize=(7.4, 0.62 * len(rows) + 1.4), facecolor=SURFACE)
    y = list(range(len(rows)))
    h = 0.36
    a = [r["within1"] for r in rows]
    b = [r["decision_ok"] for r in rows]
    ax.barh([v - h / 2 - 0.01 for v in y], a, height=h, color=BLUE, label="CES within ±1")
    ax.barh([v + h / 2 + 0.01 for v in y], b, height=h, color=ORANGE, label="High-effort decision correct")
    for v, va, vb in zip(y, a, b):
        ax.text(va + 0.01, v - h / 2 - 0.01, f"{va:.0%}", va="center", fontsize=8, color=TEXT)
        ax.text(vb + 0.01, v + h / 2 + 0.01, f"{vb:.0%}", va="center", fontsize=8, color=TEXT)
    ax.set_yticks(y, [f"{r['label']} (n={r['n']})" for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.12)
    ax.set_xticks([0, .25, .5, .75, 1], ["0%", "25%", "50%", "75%", "100%"])
    ax.grid(axis="x", color="#ececec", lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title("Results by case type (run 1)", loc="left", fontsize=12, color=TEXT)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.07), ncol=2, frameon=False, fontsize=8)
    fig.tight_layout()
    p2 = out / "trap_results.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    return [p1.name, p2.name]


# ---------------------------------------------------------------------------------------- report

def build_report(results: dict[int, list[Assessment]], gold: dict[int, dict], meta: dict, out: Path) -> str:
    runs = meta["runs"]
    ok_ids = [tid for tid in sorted(results) if results[tid][0].error is None]
    errors = [(tid, r.error) for tid in sorted(results) for r in results[tid] if r.error]
    p = {tid: results[tid][0] for tid in ok_ids}  # primary run
    g = {tid: gold[tid] for tid in ok_ids}

    gold_ces = [int(g[t]["ces"]) for t in ok_ids]
    pred_ces = [p[t].ces for t in ok_ids]
    agree = ces_agreement(gold_ces, pred_ces)
    hi = precision_recall([c >= HIGH for c in gold_ces], [c >= HIGH for c in pred_ces])
    esc_gold = [int(g[t]["ces"]) >= HIGH or g[t]["urgency"] == "urgent" for t in ok_ids]
    esc_pred = [p[t].ces >= HIGH or p[t].urgency == "urgent" for t in ok_ids]
    esc = precision_recall(esc_gold, esc_pred)
    topic_acc = sum(p[t].topic == g[t]["topic"] for t in ok_ids) / len(ok_ids)
    urg_acc = sum(p[t].urgency == g[t]["urgency"] for t in ok_ids) / len(ok_ids)
    urg_m = confusion([g[t]["urgency"] for t in ok_ids], [p[t].urgency for t in ok_ids], URGENCIES)
    topic_m = confusion([g[t]["topic"] for t in ok_ids], [p[t].topic for t in ok_ids], TOPICS)
    two = [t for t in ok_ids if g[t]["secondary_topic"]]
    two_sec = sum(p[t].secondary_topic == g[t]["secondary_topic"] for t in two)

    # reproducibility
    multi = [t for t in sorted(results) if len(results[t]) == runs and all(r.error is None for r in results[t])]
    flips = {"ces": [], "high": [], "topic": [], "urgency": []}
    for t in multi:
        rs = results[t]
        if len({r.ces for r in rs}) > 1:
            flips["ces"].append(t)
        if len({r.ces >= HIGH for r in rs}) > 1:
            flips["high"].append(t)
        if len({r.topic for r in rs}) > 1:
            flips["topic"].append(t)
        if len({r.urgency for r in rs}) > 1:
            flips["urgency"].append(t)
    per_run = []
    for k in range(runs):
        ids = [t for t in sorted(results) if len(results[t]) > k and results[t][k].error is None]
        a = ces_agreement([int(gold[t]["ces"]) for t in ids], [results[t][k].ces for t in ids])
        h = precision_recall([int(gold[t]["ces"]) >= HIGH for t in ids], [results[t][k].ces >= HIGH for t in ids])
        per_run.append([k + 1, len(ids), _pct(a["exact"]), _pct(a["within1"]), f"{a['qwk']:.2f}",
                        _pct(h["precision"]), _pct(h["recall"])])

    # needs-review flag: how much of the decision risk does it catch?
    review = {t: decide(p[t].ces, p[t].urgency, p[t].confidence).needs_review for t in ok_ids}
    wrong_dec = [t for t in ok_ids if (p[t].ces >= HIGH) != (int(g[t]["ces"]) >= HIGH)]
    flagged_share = sum(review.values()) / len(ok_ids)
    wrong_caught = sum(review[t] for t in wrong_dec)
    flip_caught = sum(review.get(t, False) for t in flips["high"])

    # cost / latency over all calls
    allr = [r for t in results for r in results[t] if r.error is None]
    lat = [r.latency_s for r in allr]
    cost = [r.cost_usd for r in allr]
    total_cost = sum(r.cost_usd for t in results for r in results[t])
    tok_in = sum(r.usage.get("input_tokens", 0) + r.usage.get("cache_read_input_tokens", 0)
                 + r.usage.get("cache_creation_input_tokens", 0) for r in allr)
    tok_out = sum(r.usage.get("output_tokens", 0) for r in allr)

    # traps
    trap_rows = []
    for key, label in TRAP_NAMES.items():
        ids = [t for t in ok_ids if g[t]["trap"] == key]
        if not ids:
            continue
        trap_rows.append({
            "key": key, "label": label, "n": len(ids),
            "exact": sum(p[t].ces == int(g[t]["ces"]) for t in ids) / len(ids),
            "within1": sum(abs(p[t].ces - int(g[t]["ces"])) <= 1 for t in ids) / len(ids),
            "decision_ok": sum((p[t].ces >= HIGH) == (int(g[t]["ces"]) >= HIGH) for t in ids) / len(ids),
            "gold": [int(g[t]["ces"]) for t in ids], "pred": [p[t].ces for t in ids],
            "topic_ok": sum(p[t].topic == g[t]["topic"] for t in ids) / len(ids),
        })
    normal_ids = [t for t in ok_ids if not g[t]["trap"]]
    if normal_ids:
        trap_rows.append({
            "key": "-", "label": "Regular tickets (no trap)", "n": len(normal_ids),
            "exact": sum(p[t].ces == int(g[t]["ces"]) for t in normal_ids) / len(normal_ids),
            "within1": sum(abs(p[t].ces - int(g[t]["ces"])) <= 1 for t in normal_ids) / len(normal_ids),
            "decision_ok": sum((p[t].ces >= HIGH) == (int(g[t]["ces"]) >= HIGH) for t in normal_ids) / len(normal_ids),
            "gold": None, "pred": None,
            "topic_ok": sum(p[t].topic == g[t]["topic"] for t in normal_ids) / len(normal_ids),
        })

    charts = make_charts(gold_ces, pred_ces, trap_rows, out) if meta.get("charts", True) else []

    missed = [t for t in ok_ids if int(g[t]["ces"]) >= HIGH and p[t].ces < HIGH]
    false_alarms = [t for t in ok_ids if int(g[t]["ces"]) < HIGH and p[t].ces >= HIGH]
    big_misses = [t for t in ok_ids if abs(p[t].ces - int(g[t]["ces"])) >= 2]

    def ticket_rows(ids):
        return [[f"#{t}", g[t]["ces"], p[t].ces, g[t]["trap"] or "-", factor_summary(g[t]),
                 ", ".join(s["type"] for s in p[t].effort_signals) or "-",
                 p[t].reason.replace("|", "/")] for t in ids]

    ticket_hdr = ["ticket", "gold", "pred", "trap", "gold factors", "signals the model listed", "model reason"]
    L = []
    L += [
        "# Backtest report",
        "",
        f"*Generated {meta['generated']} · scorer `{meta['scorer']}` · model `{meta['model']}` · "
        f"effort `{meta['effort']}` · prompt `{meta['prompt_version']}` · dataset `{meta['dataset']}` "
        f"({meta['text_mode']} text) · {len(results)} tickets × {runs} run(s)*",
        "",
        "> **Read this first.** The tickets are synthetic and the gold labels come from explicit rules"
        " (`data/labeling_rules.md`), not from a real support team. The scorer's rubric"
        " (`ces_agent/prompt.py`) describes the same effort principles in words, without the point"
        " formula. So these numbers show whether the scorer applies a clear effort policy consistently."
        " They do not show agreement with any particular team. That needs the client's own"
        " historical tickets (see the checklist at the end).",
        "",
    ]
    if meta["scorer"] == "stub":
        L += ["> **Stub scorer.** This run uses the offline keyword heuristic, which mirrors the dataset"
              " rules. Its numbers are a pipeline smoke test and say nothing about quality.", ""]
    L += [
        "## Headline (run 1)",
        "",
        _md_table(["metric", "value"], [
            ["CES exact match", _pct(agree["exact"])],
            ["CES within ±1", _pct(agree["within1"])],
            ["Quadratic weighted kappa", f"{agree['qwk']:.2f}"],
            ["Mean abs. error / bias (pred − gold)", f"{agree['mae']:.2f} / {agree['bias']:+.2f}"],
            [f"High effort (CES ≥ {HIGH}) precision", f"{_pct(hi['precision'])} ({hi['tp']}/{hi['tp'] + hi['fp']})"],
            [f"High effort (CES ≥ {HIGH}) recall", f"{_pct(hi['recall'])} ({hi['tp']}/{hi['tp'] + hi['fn']})"],
            ["Escalation rule (CES ≥ 5 or urgent) precision / recall",
             f"{_pct(esc['precision'])} / {_pct(esc['recall'])}"],
            ["Topic accuracy (primary topic)", _pct(topic_acc)],
            ["Urgency accuracy", _pct(urg_acc)],
            [f"Reproducibility: CES identical in all {runs} runs", _pct(1 - len(flips['ces']) / len(multi)) if multi and runs > 1 else "n/a"],
            [f"Reproducibility: high-effort decision identical in all {runs} runs",
             _pct(1 - len(flips['high']) / len(multi)) if multi and runs > 1 else "n/a"],
            ["Needs-review flag (CES 4-5 or low confidence): share of tickets", _pct(flagged_share)],
            ["Needs-review flag: wrong high-effort decisions it covers", f"{wrong_caught}/{len(wrong_dec)}"],
            ["Needs-review flag: decision flips it covers", f"{flip_caught}/{len(flips['high'])}" if runs > 1 else "n/a"],
            ["Cost per ticket (mean, one run)", f"${sum(cost) / len(cost):.4f}" if cost else "n/a"],
            ["Latency per ticket p50 / p95", f"{percentile(lat, .5):.1f}s / {percentile(lat, .95):.1f}s" if lat else "n/a"],
            ["Errors (API / refusals)", str(len(errors))],
        ]),
        "",
    ]
    if charts:
        L += [f"![CES confusion]({charts[0]})", ""]
    L += ["## CES confusion matrix (run 1)", "", _matrix_md(confusion(gold_ces, pred_ces, list(range(1, 8))), list(range(1, 8))), ""]

    L += [f"## Missed high-effort tickets ({len(missed)})", "",
          "Gold CES ≥ 5 but predicted < 5. These customers would not have been escalated.", ""]
    L += [_md_table(ticket_hdr, ticket_rows(missed)) if missed else "_None._", ""]
    L += [f"## False alarms ({len(false_alarms)})", "", "Predicted CES ≥ 5 but gold < 5. These cost senior attention.", ""]
    L += [_md_table(ticket_hdr, ticket_rows(false_alarms)) if false_alarms else "_None._", ""]
    other_big = [t for t in big_misses if t not in missed and t not in false_alarms]
    L += [f"## Other misses of 2+ points ({len(other_big)})", ""]
    L += [_md_table(ticket_hdr, ticket_rows(other_big)) if other_big else "_None._", ""]

    L += ["## Results by case type (run 1)", ""]
    if charts:
        L += [f"![Results by case type]({charts[1]})", ""]
    L += [_md_table(["case type", "n", "exact", "within ±1", "high-effort decision correct", "topic correct", "gold → predicted CES"],
                    [[r["label"], r["n"], _pct(r["exact"]), _pct(r["within1"]), _pct(r["decision_ok"]), _pct(r["topic_ok"]),
                      (", ".join(f"{a}→{b}" for a, b in zip(r["gold"], r["pred"])) if r["gold"] else "-")]
                     for r in trap_rows]), ""]

    L += ["## Topic", "", f"Primary-topic accuracy {_pct(topic_acc)}. On the {len(two)} two-topic tickets, the "
          f"secondary topic was also identified in {two_sec}/{len(two)}.", "", _matrix_md(topic_m, TOPICS), ""]
    L += ["## Urgency", "", f"Accuracy {_pct(urg_acc)}.", "", _matrix_md(urg_m, URGENCIES), ""]

    L += [f"## Reproducibility ({runs} independent runs per ticket)", ""]
    if runs > 1 and multi:
        L += [
            "The current Claude models do not accept `temperature`, so run-to-run variation cannot be"
            " switched off and is measured instead. Each ticket was scored independently in every run.",
            "",
            _md_table(["what changed between runs", "tickets", "share"], [
                ["CES value", len(flips["ces"]), _pct(len(flips["ces"]) / len(multi))],
                ["high-effort decision (CES ≥ 5 or not)", len(flips["high"]), _pct(len(flips["high"]) / len(multi))],
                ["topic", len(flips["topic"]), _pct(len(flips["topic"]) / len(multi))],
                ["urgency", len(flips["urgency"]), _pct(len(flips["urgency"]) / len(multi))],
            ]),
            "",
            "Tickets whose high-effort decision flipped: " + (
                ", ".join(f"#{t} (gold {gold[t]['ces']}, runs {[r.ces for r in results[t]]})" for t in flips["high"]) or "none") + ".",
            "",
            _md_table(["run", "n", "exact", "within ±1", "QWK", "high-effort precision", "high-effort recall"], per_run),
            "",
        ]
    else:
        L += ["_Single run: not measured._", ""]

    L += ["## Cost and latency", "",
          _md_table(["", "value"], [
              ["API calls", len(allr)],
              ["Total cost of this backtest", f"${total_cost:.2f}"],
              ["Mean cost per scored ticket", f"${sum(cost) / len(cost):.4f}" if cost else "n/a"],
              ["Tokens in / out (all calls)", f"{tok_in:,} / {tok_out:,}"],
              ["Latency p50 / p95 / max", f"{percentile(lat, .5):.1f}s / {percentile(lat, .95):.1f}s / {max(lat):.1f}s" if lat else "n/a"],
              ["Projected cost for 1,000 tickets / month", f"${sum(cost) / len(cost) * 1000:.2f}" if cost else "n/a"],
          ]), "",
          "Cost assumes list prices in `ces_agent/pricing.py`. The fixed rubric is sent as a cached"
          " system prompt, so most input tokens after the first call are cache reads.", ""]
    if errors:
        L += ["### Errors", "", *[f"- #{t}: {e}" for t, e in errors], ""]

    L += [
        "## Before going live: checklist",
        "",
        "1. **Re-run this backtest on 150-300 of the client's real, closed tickets** labelled by two"
        " support leads independently. Measure their agreement with each other first. The scorer"
        " only has to come close to that ceiling, not beat it.",
        "2. **Agree the rubric wording with the support lead** (anchors, what counts as a handoff,"
        " the 30-day window). Every wording change gets a new prompt version and a re-run of the"
        " backtest before it ships.",
        "3. **Shadow mode for 2 weeks.** Score every new or updated ticket and write the fields, but"
        " do not post to Slack. Each day, leads review the high scores and a random sample of low"
        " scores.",
        "4. **Tune the alert threshold on shadow data.** Pick CES ≥ 5 or ≥ 6 from how many alerts"
        " per day the team can act on, and from the missed-ticket list. Missing a high-effort"
        " customer costs more than one extra alert.",
        "5. **Watch the correction rate.** Leads' edits are logged in the `decisions` table. Over 15%"
        " corrected, or a steady drift in one direction, triggers a rubric review using the"
        " exported corrections.",
        "6. **Pin the model version** and re-run this backtest before any model or prompt change."
        " Keep the recorded runs for comparison.",
        "7. **Failure handling.** If the API errors or refuses, the ticket gets a 'needs manual"
        " review' tag instead of a score. Use no silent fallback to another model.",
        "8. **Privacy.** Ticket text goes to the Anthropic API. Confirm the client's data"
        " processing terms, and keep payment card data out of the comments sent.",
        "",
        "## Prompt change log",
        "",
        meta.get("changelog") or "- `" + PROMPT_VERSION + "`: initial rubric. Not tuned on this dataset.",
        "",
    ]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------ main

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--gold", type=Path, help="default: gold_labels.csv next to the dataset")
    ap.add_argument("--mode", choices=["llm", "replay", "stub"], default="llm")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--record", type=Path, help="JSONL of raw assessments (written in llm mode, read in replay)")
    ap.add_argument("--out", type=Path, default=Path("reports"))
    ap.add_argument("--report-name", default="backtest.md")
    args = ap.parse_args(argv)
    load_dotenv(".env")

    zd = FakeZendesk(args.dataset)
    gold = load_gold(args.gold or args.dataset.parent / "gold_labels.csv")
    ids = zd.eval_ticket_ids[: args.limit] if args.limit else zd.eval_ticket_ids
    args.out.mkdir(parents=True, exist_ok=True)

    kw = {}
    if args.mode == "llm":
        model = args.model or __import__("os").environ.get("CES_MODEL") or "claude-sonnet-5-5"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
        record = args.record or args.out / "runs" / f"{stamp}-{model}-{args.effort}-{PROMPT_VERSION}.jsonl"
        record.parent.mkdir(parents=True, exist_ok=True)
        if record.exists():
            raise SystemExit(f"{record} exists; use --mode replay to re-report it")
        kw = {"model": model, "effort": args.effort, "record_path": record}
    elif args.mode == "replay":
        if not args.record:
            raise SystemExit("--record is required for replay")
        kw = {"record_path": args.record}
    scorer = make_scorer(args.mode, zd, **kw)

    results: dict[int, list[Assessment]] = defaultdict(lambda: [None] * args.runs)
    jobs = [(t, k) for k in range(args.runs) for t in ids]
    if args.mode == "llm":
        done = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(scorer.score, t, k): (t, k) for t, k in jobs}
            for f in as_completed(futs):
                t, k = futs[f]
                results[t][k] = f.result()
                done += 1
                if done % 25 == 0 or done == len(jobs):
                    spent = sum(r.cost_usd for rs in results.values() for r in rs if r)
                    print(f"  {done}/{len(jobs)} scored, ${spent:.2f} so far", flush=True)
    else:
        for t, k in jobs:
            results[t][k] = scorer.score(t, k)

    first = next(r for rs in results.values() for r in rs if r and r.error is None)
    meta = {
        "generated": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        "scorer": args.mode if args.mode != "replay" else f"replay of {args.record.name}",
        "model": first.model, "effort": kw.get("effort", args.effort if args.mode != "stub" else "-"),
        "prompt_version": first.prompt_version, "dataset": str(args.dataset),
        "text_mode": zd.doc.get("text_mode", "?"), "runs": args.runs,
    }
    if args.mode == "stub":
        meta["scorer"] = "stub"
    report = build_report(dict(results), gold, meta, args.out)
    (args.out / args.report_name).write_text(report)

    with (args.out / "backtest_results.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ticket_id", "trap", "gold_ces", "gold_topic", "gold_urgency"]
                   + [f"run{k + 1}_{c}" for k in range(args.runs) for c in ("ces", "topic", "urgency", "confidence")])
        for t in sorted(results):
            row = [t, gold[t]["trap"], gold[t]["ces"], gold[t]["topic"], gold[t]["urgency"]]
            for r in results[t]:
                row += [r.ces, r.topic, r.urgency, r.confidence] if r and not r.error else ["", "", "", ""]
            w.writerow(row)
    print(f"wrote {args.out / args.report_name}" + (f" (raw runs: {kw['record_path']})" if args.mode == "llm" else ""))


if __name__ == "__main__":
    main()
