"""Red-team probes of P2-S09, round 1, part A: the metrics module on planted tables, checked against
independent arithmetic (fractions, scikit-learn, exact Decimal binning). No database, no network.
Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S09/redteam/test_rt_p2s09_metrics.py -s`.
Every probe prints `RT <id> ...`. The random tables print their seed (L6).
"""

from __future__ import annotations

import math
import random
import resource
import time
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sklearn.metrics import cohen_kappa_score

from standard.bench import metrics

SEED = 20261117


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text}", flush=True)


def row(vid: str, system: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "value_id": vid, "entity_type": "t", "db": "d", "lang": "en", "split": "calibration",
        "system": system, "run": 0, "candidates": [], "scores": [], "gold_entities": [],
        "gold_match_types": ["exact"], "gold_status": "labeled", "answer_entity": None,
        "answer_match_type": None, "answer_candidates": [], "confidence": None, "correct": False,
        "latency_s": 0.0,
    }  # fmt: skip
    base.update(kw)
    return base


def own_recall(cases: list[tuple[list[int], list[int | None]]], ks: list[int]) -> dict[int, Fraction]:
    """Independent: an item counts when it has >= 1 non-null gold entity; a hit at k when one of the
    first k candidates is a gold entity."""
    counted = [(c, {g for g in gold if g is not None}) for c, gold in cases]
    counted = [(c, g) for c, g in counted if g]
    return {
        k: Fraction(sum(any(e in g for e in c[: max(k, 0)]) for c, g in counted), len(counted))
        for k in ks
    }


def test_rt_metrics_recall() -> None:
    cases: list[tuple[list[int], list[int | None]]] = [
        ([10, 11, 12], [10]),  # rank 1
        ([10, 11, 12], [12]),  # rank 3
        ([10, 11, 12, 13, 14, 15], [15, 13]),  # two truths, first hit rank 4
        ([], [10]),  # miss
        ([10], []),  # no truth: not counted
        ([10], [None]),  # unmappable label: not counted
    ]
    rows = [
        row(f"v{i}", "tier1:lexical", candidates=c, gold_entities=g) for i, (c, g) in enumerate(cases)
    ]
    ks = [5, 1, 3, 5]
    got = metrics.recall(rows, ks)
    want = own_recall(cases, ks)
    emit("M1.recall", f"got={got['recall_at_k']} want={ {str(k): float(v) for k, v in sorted(want.items())} } "
         f"smallest={got['smallest_k']} cap={got['cap']}")
    assert all(abs(got["recall_at_k"][str(k)] - float(want[k])) < 1e-12 for k in want)
    emit("M1.denominator", "6 rows, 2 without a usable truth -> 4 counted (the unmappable label silently leaves "
         "the recall denominator; accuracy still counts it wrong)")

    # the 0.99 line against exact fractions, every size 1..400, hits = ceil(.99 n) and one fewer
    bad = []
    for n in range(1, 401):
        need = math.ceil(Fraction(99, 100) * n)
        for hits in (need - 1, need):
            if hits < 0:
                continue
            tab = [
                row(f"v{i}", "tier1:lexical", candidates=[1] if i < hits else [2], gold_entities=[1])
                for i in range(n)
            ]
            res = metrics.recall(tab, [1])
            want_k = 1 if Fraction(hits, n) >= Fraction(99, 100) else None
            if res["smallest_k"] != want_k:
                bad.append((n, hits, res["smallest_k"], want_k))
    emit("M1.line99", f"disagreements with exact Fraction rule: {bad[:5]} (n={len(bad)})")
    assert not bad

    # ties and k edge cases
    tie = [row("a", "tier1:x", candidates=[1, 9], gold_entities=[9]), row("b", "tier1:x", candidates=[1, 9], gold_entities=[1])]
    res = metrics.recall(tie, [2, 3, 1])
    emit("M1.tie_cap", f"{res} (recall@1=.5 recall@2=1 -> smallest_k 2)")
    res = metrics.recall(tie, [0])
    emit("M1.k0", f"k_values=[0] -> {res}")
    res = metrics.recall(tie, [-3, 1])
    emit("M1.kneg", f"k_values=[-3,1] -> {res}")
    try:
        res = metrics.recall(tie, [])
    except Exception as exc:  # noqa: BLE001
        res = f"{type(exc).__name__}: {exc} (the harness refuses empty k_values before this)"
    emit("M1.k_empty", f"k_values=[] -> {res}")
    res = metrics.recall([row("a", "tier1:x", candidates=[1], gold_entities=[])], [1, 5])
    emit("M1.no_truth_type", f"type with no ground truth -> {res}")
    res = metrics.recall([], [1])
    emit("M1.no_rows", f"no rows -> {res}")
    dup = [row("a", "tier1:x", candidates=[1], gold_entities=[1]), row("a", "tier1:x", candidates=[2], gold_entities=[1])]
    res = metrics.recall(dup, [1])
    emit("M1.dup_rows", f"two rows of one value_id (hit, miss) -> {res['recall_at_k']} (last row wins silently; no refusal)")
    ws = [row("A", "tier1:x", candidates=[1], gold_entities=[1]), row("A ", "tier1:x", candidates=[2], gold_entities=[1]), row("a", "tier1:x", candidates=[2], gold_entities=[1])]
    res = metrics.recall(ws, [1])
    emit("M1.id_case_ws", f"ids 'A', 'A ', 'a' -> {res['recall_at_k']} (3 items, ids are not normalised)")


def test_rt_metrics_correct_and_tier0() -> None:
    cases = {
        "labeled_ok": (dict(gold_status="labeled", gold_entities=[5, 6], gold_match_types=["exact", "value_narrower"], answer_entity=6, answer_match_type="value_narrower"), True),
        "labeled_right_entity_wrong_type": (dict(gold_status="labeled", gold_entities=[5], gold_match_types=["exact"], answer_entity=5, answer_match_type="related"), False),
        "labeled_cross_pair": (dict(gold_status="labeled", gold_entities=[5, 6], gold_match_types=["exact", "related"], answer_entity=5, answer_match_type="related"), False),
        "labeled_none_none": (dict(gold_status="labeled", gold_entities=[None], gold_match_types=["none"], answer_entity=None, answer_match_type="none"), True),
        "labeled_unmappable_exact_null": (dict(gold_status="labeled", gold_entities=[None], gold_match_types=["exact"], answer_entity=None, answer_match_type="exact"), True),
        "labeled_abstain": (dict(gold_status="labeled", gold_entities=[5], gold_match_types=["exact"], answer_entity=None, answer_match_type=None), False),
        "invalid_ok": (dict(gold_status="invalid", answer_match_type="invalid"), True),
        "invalid_exact": (dict(gold_status="invalid", answer_entity=5, answer_match_type="exact"), False),
        "ambig_superset": (dict(gold_status="ambiguous", gold_entities=[5, 6], gold_match_types=[None, None], answer_match_type="ambiguous", answer_candidates=[5, 6, 7]), True),
        "ambig_subset": (dict(gold_status="ambiguous", gold_entities=[5, 6], gold_match_types=[None, None], answer_match_type="ambiguous", answer_candidates=[5]), False),
        "ambig_candidates_none": (dict(gold_status="ambiguous", gold_entities=[5], gold_match_types=[None], answer_match_type="ambiguous", answer_candidates=None), False),
        "ambig_empty_gold_vacuous": (dict(gold_status="ambiguous", gold_entities=[], gold_match_types=[], answer_match_type="ambiguous", answer_candidates=[]), True),
        "ambig_answered_exact": (dict(gold_status="ambiguous", gold_entities=[5, 6], gold_match_types=[None, None], answer_entity=5, answer_match_type="exact", answer_candidates=[5, 6]), False),
    }
    out = {}
    for name, (kw, want) in cases.items():
        got = metrics.correct(row("x", "tier0", **kw))
        out[name] = (got, want)
    wrong = {k: v for k, v in out.items() if v[0] != v[1]}
    emit("M2.correct", f"cases={len(out)} disagreements with the plan text (step 2): {wrong}")
    emit("M2.vacuous", "ambig_empty_gold_vacuous: an `ambiguous` answer is correct when every labelled candidate is "
         "unmappable (gold set empty) = " + str(out["ambig_empty_gold_vacuous"][0]))
    assert not wrong

    # tier 0: precision over decided, coverage over all; abstentions; duplicates
    rows = [
        row("a", "tier0", correct=True, answer_match_type="exact"),
        row("b", "tier0", correct=False, answer_match_type="exact"),
        row("c", "tier0", correct=False, answer_match_type=None),
        row("d", "tier0", correct=True, answer_match_type="invalid"),
        row("e", "tier0", correct=False, answer_match_type=None, run=1),
    ]
    emit("M3.tier0", f"{metrics.tier0(rows)} (own: decided a,b,d = 3, right a,d = 2 -> precision 2/3, coverage 3/4)")
    assert metrics.tier0(rows) == {"precision": 2 / 3, "coverage": 3 / 4}
    emit("M3.tier0_empty", f"{metrics.tier0([])}  all abstain: {metrics.tier0([row('a', 'tier0')])}")
    dup = [row("a", "tier0", correct=True, answer_match_type="exact"), row("a", "tier0", correct=False, answer_match_type="exact")]
    emit("M3.tier0_dup", f"same value twice (right, wrong) -> {metrics.tier0(dup)} (last row wins)")


def test_rt_metrics_pairs_and_flips() -> None:
    rng = random.Random(SEED)
    emit("M4.seed", f"STD seed={SEED}")
    worst = 0.0
    for trial in range(300):
        n = rng.randint(1, 40)
        pa_, pb_ = rng.random(), rng.random()
        a_ok = [rng.random() > pa_ for _ in range(n)]
        b_ok = [rng.random() > pb_ for _ in range(n)]
        A = {f"v{i}": row(f"v{i}", "tier3:A", correct=a_ok[i]) for i in range(n)}
        B = {f"v{i}": row(f"v{i}", "tier3:B", correct=b_ok[i]) for i in range(n)}
        got = metrics.pair(A, B)
        wa, wb = a_ok.count(False) / n, b_ok.count(False) / n
        both = sum((not x) and (not y) for x, y in zip(a_ok, b_ok)) / n
        want_corr = both / (wa * wb) if wa * wb else None
        assert (got["error_correlation"] is None) == (want_corr is None), (trial, got, want_corr)
        if want_corr is not None:
            worst = max(worst, abs(got["error_correlation"] - want_corr))
        # kappa independently with scikit-learn (None when it would divide by zero: all one class both)
        if len(set(a_ok)) == 1 and len(set(b_ok)) == 1 and a_ok[0] == b_ok[0]:
            assert got["kappa"] is None, (trial, got)
        else:
            sk = cohen_kappa_score(a_ok, b_ok)
            if got["kappa"] is None:
                assert math.isnan(sk), (trial, got, sk)
            else:
                worst = max(worst, abs(got["kappa"] - sk))
    emit("M4.pairs", f"300 random tables: max |code - independent| = {worst:.3e} (sklearn kappa, own P(both)/(P(A)P(B)))")
    assert worst < 1e-9
    # degenerate
    A = {"v": row("v", "tier3:A", correct=True)}
    B = {"v": row("v", "tier3:B", correct=True)}
    emit("M4.all_right", f"{metrics.pair(A, B)}")
    A = {"v": row("v", "tier3:A", correct=False)}
    B = {"v": row("v", "tier3:B", correct=False)}
    emit("M4.all_wrong", f"{metrics.pair(A, B)}")
    emit("M4.no_overlap", f"{metrics.pair({'a': row('a', 'x', correct=True)}, {'b': row('b', 'x', correct=True)})}")
    # compute() on a table with tier3 systems incl. a system name that starts with tier3 but a different
    # sort order, and a model name with a colon
    rows = []
    for i in range(6):
        rows.append(row(f"v{i}", "tier3:m:1", correct=i % 2 == 0, gold_match_types=["exact"]))
        rows.append(row(f"v{i}", "tier3:m:2", correct=i % 3 == 0, gold_match_types=["exact"]))
        rows.append(row(f"v{i}", "tier3:m:1", run=1, correct=False, answer_entity=i % 2))
    res = metrics.compute(rows, [1])
    emit("M4.compute", f"systems={sorted(res['systems'])} pairs={res['pairs']}")

    # flips
    f = [
        row("a", "s", answer_entity=1, answer_match_type="exact"), row("a", "s", run=1, answer_entity=1, answer_match_type="exact"),
        row("b", "s", answer_entity=1, answer_match_type="exact"), row("b", "s", run=1, answer_entity=2, answer_match_type="exact"),
        row("c", "s", answer_entity=1, answer_match_type="exact"), row("c", "s", run=1, answer_entity=1, answer_match_type="related"),
        row("d", "s", answer_entity=None, answer_match_type="none"), row("d", "s", run=1, answer_entity=None, answer_match_type="none"),
        row("e", "s", answer_entity=1, answer_match_type="exact"),  # no second run: not counted
    ]
    emit("M5.flips", f"{metrics.flip_rate(f)} (own: a no, b yes, c yes, d no, e not counted -> 2/4 = 0.5)")
    assert metrics.flip_rate(f) == 0.5
    emit("M5.flips_none", f"{metrics.flip_rate([row('e', 's')])} {metrics.flip_rate([])}")
    c = metrics.confusion(f)
    emit("M5.confusion", f"{c}")


def test_rt_metrics_ece() -> None:
    rng = random.Random(SEED + 1)
    worst = 0.0
    for trial in range(200):
        n = rng.randint(1, 60)
        conf = [rng.choice([0.0, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0, rng.random()]) for _ in range(n)]
        ok = [rng.random() < 0.5 for _ in range(n)]
        rows = [row(f"v{i}", "tier3:x", confidence=conf[i], correct=ok[i]) for i in range(n)]
        got = metrics.ece(rows)
        # exact binning: floor(Decimal(repr(c))*10) on the decimal value the owner reads, top edge 1.0 in the last bin
        bins: dict[int, list[int]] = {}
        for i, c in enumerate(conf):
            b = min(int(Decimal(repr(c)) * 10), 9)
            bins.setdefault(b, []).append(i)
        want = sum(
            len(ix) / n * abs(sum(ok[i] for i in ix) / len(ix) - sum(conf[i] for i in ix) / len(ix))
            for ix in bins.values()
        )
        worst = max(worst, abs(got - want))
    emit("M6.ece", f"200 random tables vs exact Decimal binning: max diff {worst:.3e}")
    assert worst < 1e-12
    # float edge: a confidence just below a bin edge
    c = math.nextafter(0.3, 0)
    exact_bin = min(int(Decimal(repr(c)) * 10), 9)
    code_bin = min(int(c * 10), 9)
    emit("M6.edge", f"confidence={c!r} exact bin {exact_bin}, code bin {code_bin}"
         + ("  MISMATCH" if exact_bin != code_bin else ""))
    for bad in (float("nan"), -0.2, 1.7):
        try:
            r = metrics.ece([row("a", "t", confidence=bad, correct=True)])
            emit("M6.badconf", f"confidence={bad} -> {r}")
        except Exception as exc:  # noqa: BLE001
            emit("M6.badconf", f"confidence={bad} -> {type(exc).__name__}: {exc}")
    emit("M6.empty", f"{metrics.ece([])} {metrics.ece([row('a', 't')])}")


def test_rt_metrics_scale() -> None:
    """Time and memory of metrics.compute on N items x 4 systems; extrapolated to 1 million items."""
    n = 100_000
    rows = []
    for i in range(n):
        rows.append(row(f"v{i}", "tier0", correct=i % 3 == 0, answer_match_type="exact" if i % 2 else None, lang="en" if i % 2 else "de", db=f"d{i % 7}"))
        rows.append(row(f"v{i}", "tier1:lexical", candidates=[i, i + 1, i + 2], gold_entities=[i + (i % 4)]))
        rows.append(row(f"v{i}", "tier3:m", correct=i % 5 != 0, answer_entity=i, answer_match_type="exact", gold_match_types=["exact"]))
        rows.append(row(f"v{i}", "tier3:m", run=1, answer_entity=i + (i % 9 == 0), answer_match_type="exact", gold_match_types=["exact"]))
    t = time.perf_counter()
    res = metrics.compute(rows, [1, 5, 10])
    dt = time.perf_counter() - t
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    emit("M7.scale", f"{n} items ({len(rows)} rows): compute {dt:.2f}s, process peak RSS {rss:.0f} MB; "
         f"x10 = about {dt * 10:.0f}s and {rss * 10 / 1024:.1f} GB for 1 million items (every row of every system is a "
         f"python dict held in memory; `pq.read_table(...).to_pylist()` of labels adds more)")
    assert res["systems"]
