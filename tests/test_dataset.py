"""The generated dataset is reproducible, balanced and labelled by rules only."""

import csv
import json
from pathlib import Path

import pytest

from ces_agent.dataset.generate import FACTOR_KEYS, main
from ces_agent.dataset.labeling import Factors, label

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("ds")
    main(["--scenarios", str(ROOT / "data/scenarios.yaml"), "--out", str(out)])
    return out


def _gold(path):
    return list(csv.DictReader((path / "gold_labels.csv").open()))


def test_size_and_high_effort_ratio(generated):
    gold = _gold(generated)
    assert len(gold) >= 80
    ratio = sum(int(r["high_effort"]) for r in gold) / len(gold)
    assert 0.20 <= ratio <= 0.25
    traps = {r["trap"] for r in gold}
    assert {"angry_first_contact", "polite_fourth_contact", "limited_english", "two_topics"} <= traps
    assert {int(r["ces"]) for r in gold} == set(range(1, 8))  # every CES value, incl. the 4/5 boundary


def test_gold_equals_rules_applied_to_recorded_factors(generated):
    for r in _gold(generated):
        kw = {k: (r[k] == "True") if r[k] in ("True", "False") else (int(r[k]) if r[k].isdigit() else r[k])
              for k in FACTOR_KEYS}
        g = label(Factors(issue=r["issue"], secondary_issue=r["secondary_issue"] or None, **kw))
        assert (g.ces, g.topic, g.urgency) == (int(r["ces"]), r["topic"], r["urgency"])


def test_deterministic(generated, tmp_path):
    main(["--scenarios", str(ROOT / "data/scenarios.yaml"), "--out", str(tmp_path)])
    for name in ("tickets.json", "gold_labels.csv"):
        assert (tmp_path / name).read_bytes() == (generated / name).read_bytes()


def test_eval_tickets_have_no_label_fields(generated):
    doc = json.loads((generated / "tickets.json").read_text())
    ids = set(doc["eval_ticket_ids"])
    assert ids == {int(r["ticket_id"]) for r in _gold(generated)}
    for t in doc["tickets"]:
        assert t["tags"] == [] and t["priority"] is None
        assert all(cf["value"] is None for cf in t["custom_fields"])
