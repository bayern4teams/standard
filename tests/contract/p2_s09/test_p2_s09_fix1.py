"""P2-S09 fix round 1 (REDTEAM F1): `std bench run` range-checks `k_values` and `pool` at load.

Spec: 30-phase-2.md P2-S09, step 4 (recall@k "for k in `k_values`") and step 5 ("the smallest k");
config block (`pool: 50`, `k_values: [1, 5, 10, 20, 50]`). The plan has no sentence that states the
range. A k is a count of candidates kept, so it is an integer >= 1. The pool is the number of
candidates tier 1 keeps, so it is an integer >= 1 (a pool of 0 or less empties or truncates every
candidate list). Owner items not tested here: whether `pool` must be >= the largest k, whether a
run that ends with no usable k is refused, and whether `std policy approve` refuses k <= 0 (see
evidence/P2-S09/TESTS_FAIL.md, "Fix round 1").

A refused config exits non-zero (the existing BenchError code is 1; the exit code is not asserted
beyond that), prints one `error:` line with a `Fix:`, no traceback, and writes no report folder and
no `benchmark.run` event.
"""

from __future__ import annotations

from pathlib import Path

from p2_s09_world import BenchWorld, bench_world, printed
from p2_s10_world import event_count
from support.containers import PgServer, WorkDb


def _write(w: BenchWorld, name: str, k_values: str, pool: str = "50") -> Path:
    path = w.env.parent / f"{name}.yaml"
    path.write_text(
        f"name: {name}\n"
        "entity_types: [organization]\n"
        "split: calibration\n"
        f"tier1: {{embedders: [], rerankers: [], pool: {pool}}}\n"
        "tier2: {models: []}\n"
        "tier3: {models: [], max_tool_calls: 4}\n"
        f"k_values: {k_values}\n",
        encoding="utf-8",
    )
    return path


def _assert_refused(
    w: BenchWorld, work_db: WorkDb, case: str, key: str, k_values: str, pool: str = "50"
) -> None:
    name = f"{w.name}-{case}"
    done = w.bench(_write(w, name, k_values, pool))
    shown = printed(done)
    where = f"k_values {k_values}, pool {pool}"
    assert done.returncode != 0, f"{where}: the config was accepted (exit 0):\n{shown[-1500:]}"
    assert "Traceback" not in shown, f"{where}: traceback instead of a message:\n{shown[-1500:]}"
    lines = [ln for ln in done.stderr.splitlines() if ln.strip()]
    assert len(lines) == 1 and lines[0].startswith("error:"), (
        f"{where}: expected one `error:` line, got {lines}"
    )
    assert "Fix:" in lines[0], f"{where}: the message has no Fix: {lines[0]}"
    assert key in lines[0], f"{where}: the message does not name {key}: {lines[0]}"
    assert w.runs(name) == [], f"{where}: the refused run wrote a report folder {w.runs(name)}"
    assert event_count(work_db, "benchmark.run") == 0, f"{where}: a benchmark.run was recorded"


def test_P2_S09_X04_a_k_of_zero_or_less_is_refused_at_config_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _assert_refused(w, work_db, "kzero", "k_values", "[0]")
        _assert_refused(w, work_db, "kneg", "k_values", "[-5, 5]")
        _assert_refused(w, work_db, "kmixed", "k_values", "[1, 0, 5]")
        # Controls, refused today already and to stay so: an empty and a missing list.
        _assert_refused(w, work_db, "kempty", "k_values", "[]")
        _assert_refused(w, work_db, "knone", "k_values", "null")
        assert event_count(work_db, "benchmark.run") == 0, "a refused run recorded benchmark.run"

        # Control: a valid list still runs.
        ok = w.bench(_write(w, f"{w.name}-ok", "[1, 5]", "5"))
        w.only_run(ok, f"{w.name}-ok")


def test_P2_S09_X05_a_k_that_is_not_an_integer_is_refused_at_config_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _assert_refused(w, work_db, "kfloat", "k_values", "[1.9]")
        _assert_refused(w, work_db, "kfloat5", "k_values", "[1, 5.5]")
        _assert_refused(w, work_db, "knull", "k_values", "[null]")
        _assert_refused(w, work_db, "kbool", "k_values", "[true]")
        _assert_refused(w, work_db, "kstr", "k_values", "[a]")
        assert event_count(work_db, "benchmark.run") == 0, "a refused run recorded benchmark.run"


def test_P2_S09_X06_a_pool_below_one_or_not_an_integer_is_refused_at_config_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _assert_refused(w, work_db, "pzero", "pool", "[1, 5]", "0")
        _assert_refused(w, work_db, "pneg", "pool", "[1, 5]", "-1")
        _assert_refused(w, work_db, "pfloat", "pool", "[1, 5]", "2.5")
        _assert_refused(w, work_db, "pnull", "pool", "[1, 5]", "null")
        assert event_count(work_db, "benchmark.run") == 0, "a refused run recorded benchmark.run"

        # Control: a pool of 1 is the smallest valid one.
        ok = w.bench(_write(w, f"{w.name}-ok", "[1]", "1"))
        w.only_run(ok, f"{w.name}-ok")
