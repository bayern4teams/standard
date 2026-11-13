"""P1-S10 extras of the plan's text (20-phase-1.md P1-S10): the undo is owner-only, a batch is
undone once, an unknown batch is refused, and an apply after an undo writes the mapping again.
"""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
from p1_s04_world import ACTOR, out
from p1_s10_world import assert_undone, batches, history_of, table_hash, undo, undo_ok
from support.cli import run_std
from support.containers import PgServer, WorkDb

ROWS = 3000
EXIT_OWNER_ONLY = 3  # 02 §4: an owner-only command run without a terminal


def test_P1_S10_owner_only_the_undo_without_a_terminal_changes_nothing(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The undo changes source data (plan): with no terminal it exits 3, says it is owner-only
    and writes nothing (no source row, no batch, no event)."""
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=40) as w:
        w.apply_ok(chunk_rows=500)
        [batch] = w.batches()
        after_apply = table_hash(w.db)

        args = ["writeback", "undo", "--binding", str(w.binding_id)]
        args += ["--batch", str(batch["batch_id"]), "--actor", ACTOR, "--actor-type", "human"]
        r = run_std(args, w.env)

        assert r.returncode == EXIT_OWNER_ONLY, f"exit {r.returncode}:\n{out(r)}"
        assert "owner-only" in out(r), out(r)
        assert table_hash(w.db) == after_apply
        assert [b["status"] for b in batches(work_db, w.binding_id)] == ["done"]
        assert not s09.work_rows(
            work_db, "SELECT 1 FROM work.decision_event WHERE action = 'writeback.undo'"
        )


def test_P1_S10_a_batch_is_undone_once_and_an_unknown_batch_is_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The original batch gets the status `undone`, so a second undo of it, and an undo of a batch
    that does not exist, exit non-zero, name the batch and change nothing."""
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=40) as w:
        before = table_hash(w.db)
        w.apply_ok(chunk_rows=500)
        [batch] = w.batches()
        undo_ok(w.env, w.binding_id, batch["batch_id"])
        assert table_hash(w.db) == before
        n_batches = len(batches(work_db, w.binding_id))
        assert n_batches == 2, n_batches

        for batch_id in (batch["batch_id"], 987_654_321):
            code, printed = undo(w.env, w.binding_id, batch_id)
            assert code != 0, f"`std writeback undo` of batch {batch_id} exited 0:\n{printed}"
            assert str(batch_id) in printed, (
                f"the refusal does not name batch {batch_id}:\n{printed}"
            )
            assert table_hash(w.db) == before
            assert len(batches(work_db, w.binding_id)) == n_batches


def test_P1_S10_an_apply_after_an_undo_writes_the_mapping_again(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """After the undo the table is as before apply, so the next apply writes the same result as
    the first one; the undone batch is not the "previous done batch", so its history keys have no
    `old_entity` (the rows were NULL)."""
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=40) as w:
        w.apply_ok(chunk_rows=500)
        after_first = table_hash(w.db)
        [first] = w.batches()
        history = history_of(work_db, first["batch_id"])
        undo_ok(w.env, w.binding_id, first["batch_id"])
        assert_undone(work_db, w.binding_id, first["batch_id"], history, 1)

        w.apply_ok(chunk_rows=500)

        assert table_hash(w.db) == after_first
        want = s09.oracle(work_db, w.binding_id)
        s09.assert_all_written(s09.compare(w, want), want, ROWS)
        [*_, last] = batches(work_db, w.binding_id)
        assert (last["kind"], last["status"]) == ("id_status", "done")
        assert last["batch_id"] > first["batch_id"]
        keys = history_of(work_db, last["batch_id"])[1]
        assert keys and all(k[2] is None for k in keys), "the undone batch was used as old content"
