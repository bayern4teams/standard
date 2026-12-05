"""P1-S15 contract tests T01-T03: the phase-1 exit criteria X1.1, X1.2 and X1.3
(20-phase-1.md P1-S15; design.md D14, D15, X1).

One fixture per test, three bindings (PostgreSQL atomic `t.skills`, PostgreSQL JSON-array
`m.skills`, ClickHouse `people.skills` with the chained context):

- T01 (X1.1): `std run` twice — the second run's `work.run.matcher_calls` is 0 for every tier of
  every binding (P1-S06 T01's second-run sentence, here over all three value shapes at once).
- T02 (X1.2): `std writeback apply` then `std writeback undo` (the owner, under a terminal) on
  all three bindings — the before/after snapshots are equal by the P1-S10 T01 method: the SHA-256
  of the sorted rows with all columns on PostgreSQL, the result of `SELECT <col>_std_id,
  <col>_std_status` on ClickHouse.
- T03 (X1.3): through the same applies, `pg_class.relfilenode` of both PostgreSQL tables is
  unchanged, the active `system.parts` of the ClickHouse table are unchanged, and the write-back
  guard passes: no `CREATE TABLE AS`, `VACUUM FULL`, `CLUSTER` or `pg_repack` anywhere in
  `src/standard/writeback/` (the guard the P1-S09 step text names).

Expected values come from the plan's text and from the test's own construction (L2): the worlds,
the confirmations and the plan scripts are the locked helpers of P1-S04, P1-S06, P1-S08, P1-S09,
P1-S10 and P1-S12 — an exit gate certifies those steps, so it re-runs them, it does not re-invent
them.
"""

from __future__ import annotations

import random
import re
from pathlib import Path

from p1_s10_world import assert_undone, history_of, undo_ok
from p1_s15_world import ExitWorld, exit_world
from support.cli import REPO
from support.containers import ChServer, PgServer, WorkDb

# The guard of 20-phase-1.md P1-S09: "Never used: CREATE TABLE AS, VACUUM FULL, CLUSTER,
# pg_repack ... A guard greps src/standard/writeback/ for these words and fails on a hit."
BANNED: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CREATE TABLE AS", re.compile(r"\bcreate\s+table\s+as\b", re.IGNORECASE)),
    ("VACUUM FULL", re.compile(r"\bvacuum\s+full\b", re.IGNORECASE)),
    ("CLUSTER", re.compile(r"\bcluster\b", re.IGNORECASE)),
    ("pg_repack", re.compile(r"\bpg_repack\b", re.IGNORECASE)),
)


def writeback_guard_hits() -> list[str]:
    """The `file:line: word` hits of the banned words in `src/standard/writeback/` (empty = the
    guard passes)."""
    found: list[str] = []
    for path in sorted((REPO / "src" / "standard" / "writeback").rglob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for word, pattern in BANNED:
                if pattern.search(line):
                    found.append(f"{path.relative_to(REPO)}:{n}: {word}")
    return found


def all_zero(run: dict[str, object]) -> bool:
    """The plan's `matcher_calls` = 0: no tier of the run evaluated a value."""
    return all(int(v) == 0 for v in dict(run["matcher_calls"]).values())  # type: ignore[arg-type]


def evaluated(run: dict[str, object]) -> int:
    return sum(int(v) for v in dict(run["matcher_calls"]).values())  # type: ignore[arg-type]


# --------------------------------------------------------------------------- T01 (X1.1)


def test_P1_S15_T01_second_run_needs_no_matcher_on_any_of_the_three_bindings(
    refdb: PgServer, src_pg: PgServer, src_ch: ChServer, work_db: WorkDb,
    tmp_path: Path, rng: random.Random,
) -> None:  # fmt: skip
    with exit_world(refdb, src_pg, src_ch, work_db, tmp_path, rng) as w:
        bindings = [w.b_atom, w.b_multi, w.b_ch]
        first = {bid: w.run_ok(bid) for bid in bindings}
        second = {bid: w.run_ok(bid) for bid in bindings}
        for bid in bindings:
            assert evaluated(first[bid]) > 0, (
                f"binding {bid}: the FIRST run evaluated nothing ({first[bid]['matcher_calls']}):"
                " the fixture matches nothing, so the second-run claim would prove nothing"
            )
            assert all_zero(second[bid]), (
                f"binding {bid} (X1.1): the second run still called the matcher:"
                f" {second[bid]['matcher_calls']}"
            )


# --------------------------------------------------------------------------- T02 (X1.2)


def test_P1_S15_T02_apply_then_undo_gives_every_binding_its_table_back_exactly(
    refdb: PgServer, src_pg: PgServer, src_ch: ChServer, work_db: WorkDb,
    tmp_path: Path, rng: random.Random,
) -> None:  # fmt: skip
    with exit_world(refdb, src_pg, src_ch, work_db, tmp_path, rng) as w:
        for bid in (w.b_atom, w.b_multi, w.b_ch):
            w.run_ok(bid)

        # PostgreSQL: the snapshot hash of all columns of the bound table (P1-S10 T01).
        for bid, table in w.pg_bindings:
            _pg_apply_undo(w, work_db, bid, table)

        # ClickHouse: the ALIAS columns show what they showed before apply (P1-S10 T01).
        before, map_before = w.ch_state(), w.ch_map()
        w.apply_ok(w.b_ch)
        assert w.ch_state() != before, "apply changed nothing on ClickHouse: it proves nothing"
        [batch] = w.batches(w.b_ch)
        history = history_of(work_db, batch["batch_id"])
        undo_ok(w.env, w.b_ch, batch["batch_id"])
        assert w.ch_state() == before, "the ALIAS columns are not the state before apply"
        assert w.ch_map() == map_before, "std.map is not the map of before apply"
        assert_undone(work_db, w.b_ch, batch["batch_id"], history, 1)


def _pg_apply_undo(w: ExitWorld, work: WorkDb, bid: int, table: str) -> None:
    before = w.pg_snapshot(table)
    w.apply_ok(bid)
    assert w.pg_snapshot(table) != before, f"apply changed nothing on public.{table}"
    [batch] = w.batches(bid)
    history = history_of(work, batch["batch_id"])
    undo_ok(w.env, bid, batch["batch_id"])
    assert w.pg_snapshot(table) == before, f"public.{table} is not the table of before apply"
    assert_undone(work, bid, batch["batch_id"], history, 1)


# --------------------------------------------------------------------------- T03 (X1.3)


def test_P1_S15_T03_apply_clones_no_table_and_the_writeback_guard_passes(
    refdb: PgServer, src_pg: PgServer, src_ch: ChServer, work_db: WorkDb,
    tmp_path: Path, rng: random.Random,
) -> None:  # fmt: skip
    hits = writeback_guard_hits()
    assert not hits, f"the write-back guard fails (20-phase-1.md P1-S09): {hits}"
    with exit_world(refdb, src_pg, src_ch, work_db, tmp_path, rng) as w:
        for bid in (w.b_atom, w.b_multi, w.b_ch):
            w.run_ok(bid)
        nodes_before, parts_before = w.pg_relfilenodes(), w.ch_parts()
        for bid in (w.b_atom, w.b_multi, w.b_ch):
            w.apply_ok(bid)
        assert w.pg_relfilenodes() == nodes_before, (
            f"relfilenode changed: {nodes_before} -> {w.pg_relfilenodes()}"
            " (X1.3: a table was cloned)"
        )
        assert w.ch_parts() == parts_before, (
            "the active parts of the ClickHouse table changed across apply (X1.3: the table was"
            " rewritten)"
        )
        wrote = w.pg_scalar(
            "SELECT count(*) FILTER (WHERE skills_std_status IS NOT NULL) FROM public.t"
        )
        assert int(wrote) > 0, "the apply on public.t wrote no status: the check is vacuous"
