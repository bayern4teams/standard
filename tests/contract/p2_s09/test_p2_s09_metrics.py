"""P2-S09 contract test T01 (30-phase-2.md P2-S09): the metrics on synthetic predictions with known
answers. The tables are built here and every expected number is a literal derived by hand in the
comments (L2). The surface (`standard.bench.metrics.compute`) is described in p2_s09_world.py.
"""

from __future__ import annotations

from typing import Any

from pytest import approx

K_VALUES = [1, 5, 10, 20, 50]


def prediction(system: str, value_id: str, **kw: Any) -> dict[str, Any]:
    """A predictions row; `gold` is the entity of the single label row, an answer is exact."""
    gold = kw.pop("gold", None)
    answer = kw.pop("answer", None)
    row: dict[str, Any] = {
        "value_id": value_id, "entity_type": "occupation", "db": "db1", "lang": "en",
        "split": "calibration", "system": system, "run": 0, "candidates": [],
        "gold_entities": [] if gold is None else [gold],
        "gold_match_types": [] if gold is None else ["exact"],
        "gold_status": "labeled", "answer_entity": answer,
        "answer_match_type": None if answer is None else "exact", "answer_candidates": [],
        "confidence": None, "correct": False, "latency_s": 0.01,
    }  # fmt: skip
    row.update(kw)
    return row


def compute(rows: list[dict[str, Any]], k_values: list[int]) -> dict[str, Any]:
    from standard.bench.metrics import compute as metrics

    return metrics(rows, k_values)


def test_P2_S09_T01_recall_at_k_and_the_cap_when_no_k_reaches_99_percent() -> None:
    # 5 items, system "tier1:lex". The rank of the gold entity in the candidate list:
    #   a: gold 10 at rank 1; b: gold 22 at rank 3; c: gold 35 at rank 6; d: gold 41 not listed;
    #   e: two label rows (51, 99), 51 at rank 2 (any label row counts).
    # recall@1 = {a} = 1/5 = 0.2; recall@5 = {a, b, e} = 3/5 = 0.6; recall@10 = {a, b, c, e} = 0.8.
    # No k reaches 0.99, so there is no smallest k, and the cap is the k with the highest recall:
    # k = 10 with recall 0.8.
    rows = [
        prediction("tier1:lex", "a", candidates=[10, 11, 12], gold=10),
        prediction("tier1:lex", "b", candidates=[20, 21, 22], gold=22),
        prediction("tier1:lex", "c", candidates=[30, 31, 32, 33, 34, 35], gold=35),
        prediction("tier1:lex", "d", candidates=[40], gold=41),
        prediction("tier1:lex", "e", candidates=[50, 51], gold=51, gold_entities=[51, 99],
                   gold_match_types=["exact", "exact"]),
    ]  # fmt: skip

    system = compute(rows, [1, 5, 10])["systems"]["tier1:lex"]

    assert system["recall_at_k"] == {"1": approx(0.2), "5": approx(0.6), "10": approx(0.8)}
    assert system["smallest_k"] is None
    assert system["cap"] == {"k": 10, "recall": approx(0.8)}


def test_P2_S09_T01_smallest_k_with_recall_at_least_99_percent_includes_the_boundary() -> None:
    # 100 items, gold at rank 1 for 60 items, rank 5 for 20, rank 10 for 19 and rank 20 for 1.
    # recall@1 = 60/100 = 0.6; @5 = 80/100 = 0.8; @10 = 99/100 = 0.99 (equal to the target: it
    # counts); @20 = @50 = 100/100 = 1.0. The smallest k with recall >= 0.99 is 10; no cap.
    ranks = [1] * 60 + [5] * 20 + [10] * 19 + [20]
    rows = []
    for i, rank in enumerate(ranks):
        gold = 1000 + i
        decoys = [5000 + i * 100 + j for j in range(rank - 1)]
        rows.append(prediction("tier1:lex", f"v{i}", candidates=[*decoys, gold], gold=gold))

    system = compute(rows, K_VALUES)["systems"]["tier1:lex"]

    assert system["recall_at_k"] == {
        "1": approx(0.6), "5": approx(0.8), "10": approx(0.99), "20": approx(1.0), "50": approx(1.0)
    }  # fmt: skip
    assert system["smallest_k"] == 10
    assert system.get("cap") is None


def test_P2_S09_T01_ece_error_correlation_kappa_and_flips() -> None:
    # Two judges A ("tier2:A") and B ("tier2:B") on the same 10 items i = 1..10, gold entity 1000+i.
    # Run 0 (the answer is the gold when correct, gold + 1 when not):
    #   item        1     2     3     4     5     6     7     8     9     10
    #   confidence  0.05  0.05  0.55  0.55  0.85  0.85  0.85  0.85  0.95  1.0   (both judges)
    #   A correct   F     F     T     F     T     T     T     F     T     T
    #   B correct   F     T     T     F     T     F     T     T     T     T
    # ECE with 10 equal-width bins, sum over bins of (n/10) * |accuracy - mean confidence|:
    #   A: bin [0.0,0.1) items 1,2: acc 0, conf 0.05 -> 0.2 * 0.05  = 0.010
    #      bin [0.5,0.6) items 3,4: acc 0.5, conf 0.55 -> 0.2 * 0.05 = 0.010
    #      bin [0.8,0.9) items 5-8: acc 0.75, conf 0.85 -> 0.4 * 0.10 = 0.040
    #      bin [0.9,1.0] items 9,10: acc 1, conf 0.975 -> 0.2 * 0.025 = 0.005   ECE_A = 0.065
    #   B: bin 0: acc 0.5, conf 0.05 -> 0.2 * 0.45 = 0.09; bin 5: acc 0.5 -> 0.01;
    #      bin 8: items 5-8 T,F,T,T acc 0.75 -> 0.04; bin 9: acc 1 -> 0.005     ECE_B = 0.145
    # Error correlation = P(both wrong) / (P(A wrong) * P(B wrong)): A wrong on 1,2,4,8 = 0.4;
    #   B wrong on 1,4,6 = 0.3; both wrong on 1,4 = 0.2 -> 0.2 / (0.4 * 0.3) = 5/3.
    # Cohen's kappa on correctness: both right on 3,5,7,9,10 and both wrong on 1,4 give observed
    #   agreement 0.7; chance agreement 0.6 * 0.7 + 0.4 * 0.3 = 0.54 -> (0.7 - 0.54) / (1 - 0.54)
    #   = 0.16 / 0.46 = 8/23.
    # Run 1 (shuffled): every row is as in run 0 except A's answers on items 1, 2 and 4 (wrong in
    #   run 0): they become gold + 2 (still wrong). Flips A = 3/10 = 0.3; B = 0/10 = 0.0.
    conf = [0.05, 0.05, 0.55, 0.55, 0.85, 0.85, 0.85, 0.85, 0.95, 1.0]
    right = {
        "tier2:A": [False, False, True, False, True, True, True, False, True, True],
        "tier2:B": [False, True, True, False, True, False, True, True, True, True],
    }
    rows = []
    for system, flags in right.items():
        for i, ok in enumerate(flags, start=1):
            for run in (0, 1):
                moved = system == "tier2:A" and run == 1 and i in (1, 2, 4)
                answer = 1000 + i if ok else 1000 + i + (2 if moved else 1)
                rows.append(
                    prediction(system, f"v{i}", gold=1000 + i, answer=answer, correct=ok,
                               confidence=conf[i - 1], run=run)
                )  # fmt: skip

    result = compute(rows, K_VALUES)

    a, b = result["systems"]["tier2:A"], result["systems"]["tier2:B"]
    assert a["ece"] == approx(0.065, abs=1e-9)
    assert b["ece"] == approx(0.145, abs=1e-9)
    assert a["flip_rate"] == approx(0.3)
    assert b["flip_rate"] == approx(0.0)
    pair = result["pairs"]["tier2:A|tier2:B"]
    assert pair["error_correlation"] == approx(5 / 3)
    assert pair["kappa"] == approx(8 / 23)
