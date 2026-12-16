"""Agreement metrics for the backtest (no numpy/sklearn needed)."""

from __future__ import annotations

from collections import Counter
from statistics import median


def confusion(gold: list, pred: list, labels: list) -> list[list[int]]:
    idx = {l: i for i, l in enumerate(labels)}
    m = [[0] * len(labels) for _ in labels]
    for g, p in zip(gold, pred):
        if g in idx and p in idx:
            m[idx[g]][idx[p]] += 1
    return m


def quadratic_weighted_kappa(gold: list[int], pred: list[int], labels: list[int]) -> float:
    k = len(labels)
    obs = confusion(gold, pred, labels)
    n = sum(map(sum, obs))
    if n == 0:
        return float("nan")
    row = [sum(r) for r in obs]
    col = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = (i - j) ** 2 / (k - 1) ** 2
            num += w * obs[i][j]
            den += w * row[i] * col[j] / n
    return 1.0 - num / den if den else float("nan")


def precision_recall(gold: list[bool], pred: list[bool]) -> dict:
    tp = sum(g and p for g, p in zip(gold, pred))
    fp = sum((not g) and p for g, p in zip(gold, pred))
    fn = sum(g and (not p) for g, p in zip(gold, pred))
    tn = sum((not g) and (not p) for g, p in zip(gold, pred))
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if tp else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec, "f1": f1}


def ces_agreement(gold: list[int], pred: list[int]) -> dict:
    n = len(gold)
    return {
        "n": n,
        "exact": sum(g == p for g, p in zip(gold, pred)) / n,
        "within1": sum(abs(g - p) <= 1 for g, p in zip(gold, pred)) / n,
        "mae": sum(abs(g - p) for g, p in zip(gold, pred)) / n,
        "bias": sum(p - g for g, p in zip(gold, pred)) / n,
        "qwk": quadratic_weighted_kappa(gold, pred, list(range(1, 8))),
    }


def percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def mode_share(values: list) -> float:
    """Share of the most common value (1.0 = all runs agree)."""
    return Counter(values).most_common(1)[0][1] / len(values) if values else float("nan")


__all__ = ["confusion", "quadratic_weighted_kappa", "precision_recall", "ces_agreement", "percentile",
           "mode_share", "median"]
