"""Metrics of the benchmark (30-phase-2.md P2-S09 step 4) from the rows of `predictions.parquet`.

A row is one item x system x run (`run` 0, or 1 for the shuffled second pass). Accuracy metrics read
run 0 only; flips compare run 0 with run 1. A system named `tier1:...` is a retrieval (recall@k); a
system named `tier2:...` or `tier3:...` is a judge (accuracy, ECE, error correlation, kappa).

ponytail: no isotonic calibration and no error-per-threshold table. Both need p(correct) and no
system produces one (tier 2 is not built; tier 3 answers without a probability). `ece` is computed
when a row has a `confidence`. Add them with tier 2.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

Row = dict[str, Any]
TARGET = 0.99  # X2.2: the recall that sets k
BINS = 10  # ECE: equal-width bins
JUDGES = ("tier2", "tier3")


def correct(row: Row) -> bool:
    """Whether the answer of a row is right (ground-truth-guide §8; 30-phase-2.md P2-S09 step 2).
    `labeled`: the entity and the match type equal those of one label row. `ambiguous`: the answer
    is `ambiguous` with a candidate set that holds every labelled candidate. `invalid`: `invalid`.
    """
    status, kind = row["gold_status"], row["answer_match_type"]
    if status == "invalid":
        return bool(kind == "invalid")
    if status == "ambiguous":
        gold = {e for e in row["gold_entities"] if e is not None}
        return kind == "ambiguous" and gold <= set(row["answer_candidates"] or [])
    pairs = zip(row["gold_entities"], row["gold_match_types"], strict=True)
    return bool(kind is not None and any((e, m) == (row["answer_entity"], kind) for e, m in pairs))


def _first_run(rows: list[Row], run: int = 0) -> dict[str, Row]:
    return {r["value_id"]: r for r in rows if r["run"] == run}


def recall(rows: list[Row], k_values: list[int]) -> dict[str, Any]:
    """recall@k over the items that have a labelled entity; the smallest k with recall >= 99%, or,
    when none reaches it, the `cap`: the k with the highest recall (the smallest on a tie)."""
    ranks = []
    for row in _first_run(rows).values():
        gold = {e for e in row["gold_entities"] if e is not None}
        if gold:
            found = [i for i, e in enumerate(row["candidates"], start=1) if e in gold]
            ranks.append(found[0] if found else None)
    if not ranks:
        return {"recall_at_k": {}, "smallest_k": None, "cap": None}
    ks = sorted(k_values)
    at = {k: sum(1 for r in ranks if r is not None and r <= k) / len(ranks) for k in ks}
    smallest = next((k for k in ks if at[k] >= TARGET), None)
    best = max(ks, key=lambda k: (at[k], -k))
    cap = None if smallest is not None else {"k": best, "recall": at[best]}
    return {"recall_at_k": {str(k): v for k, v in at.items()}, "smallest_k": smallest, "cap": cap}


def ece(rows: list[Row]) -> float | None:
    """Expected calibration error: sum over 10 equal-width bins of n/N * |accuracy - confidence|."""
    scored = [r for r in _first_run(rows).values() if r["confidence"] is not None]
    bins: dict[int, list[Row]] = defaultdict(list)
    for r in scored:
        bins[min(int(r["confidence"] * BINS), BINS - 1)].append(r)
    return (
        sum(
            len(b)
            / len(scored)
            * abs(sum(r["correct"] for r in b) / len(b) - sum(r["confidence"] for r in b) / len(b))
            for b in bins.values()
        )
        if scored
        else None
    )


def _answer(row: Row) -> tuple[Any, Any]:
    return row["answer_entity"], row["answer_match_type"]


def flip_rate(rows: list[Row]) -> float | None:
    """The share of items whose answer (entity or match type) differs between run 0 and run 1."""
    first, second = _first_run(rows), _first_run(rows, 1)
    both = first.keys() & second.keys()
    return sum(_answer(first[v]) != _answer(second[v]) for v in both) / len(both) if both else None


def confusion(rows: list[Row]) -> dict[str, dict[str, int]]:
    """Match-type confusion of run 0: the label's match type (or its status) by the answer's."""
    table: dict[str, Counter[str]] = defaultdict(Counter)
    for r in _first_run(rows).values():
        gold = r["gold_match_types"][0] if r["gold_status"] == "labeled" else r["gold_status"]
        table[str(gold)][str(r["answer_match_type"] or "abstain")] += 1
    return {g: dict(c) for g, c in table.items()}


def pair(a: dict[str, Row], b: dict[str, Row]) -> dict[str, float | None]:
    """P(both wrong) / (P(A wrong) * P(B wrong)) and Cohen's kappa on correctness, on the items
    both systems answered."""
    items = a.keys() & b.keys()
    if not items:
        return {"error_correlation": None, "kappa": None}
    n = len(items)
    wa = sum(not a[v]["correct"] for v in items) / n
    wb = sum(not b[v]["correct"] for v in items) / n
    both = sum(not a[v]["correct"] and not b[v]["correct"] for v in items) / n
    agree = sum(a[v]["correct"] == b[v]["correct"] for v in items) / n
    chance = (1 - wa) * (1 - wb) + wa * wb
    return {
        "error_correlation": both / (wa * wb) if wa * wb else None,
        "kappa": (agree - chance) / (1 - chance) if chance != 1 else None,
    }


def compute(rows: list[Row], k_values: list[int]) -> dict[str, Any]:
    """`{"systems": {name: {...}}, "pairs": {"A|B": {...}}}` of prediction rows."""
    by_system: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        by_system[row["system"]].append(row)
    systems: dict[str, Any] = {}
    for name, found in sorted(by_system.items()):
        if name.startswith("tier1"):
            systems[name] = recall(found, k_values)
        else:
            first = _first_run(found)
            systems[name] = {
                "accuracy": sum(r["correct"] for r in first.values()) / len(first),
                "ece": ece(found),
                "flip_rate": flip_rate(found),
                "confusion": confusion(found),
            }
    judges = sorted(n for n in by_system if n.startswith(JUDGES))
    pairs = {
        f"{x}|{y}": pair(_first_run(by_system[x]), _first_run(by_system[y]))
        for x, y in combinations(judges, 2)
    }
    return {"systems": systems, "pairs": pairs}


def tier0(rows: list[Row]) -> dict[str, float | None]:
    """Tier-0 precision (right among decided) and coverage (decided among all). A row of `tier0`
    with no `answer_match_type` is an abstention: tier 0 did not decide."""
    items = list(_first_run([r for r in rows if r["system"] == "tier0"]).values())
    decided = [r for r in items if r["answer_match_type"] is not None]
    return {
        "precision": sum(r["correct"] for r in decided) / len(decided) if decided else None,
        "coverage": len(decided) / len(items) if items else None,
    }
