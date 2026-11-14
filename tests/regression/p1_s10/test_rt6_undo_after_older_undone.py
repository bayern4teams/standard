"""RT-6 regression (evidence/P1-S09/REDTEAM.md): undo A while the newer batch B is `done` skips the
rows B changed; undoing B afterwards would then put back A's values into rows A's undo left
alone. The undo of B is refused (exit non-zero, a fix in the message), B stays `done` and the table
is unchanged. Applying B only after A was undone is a normal order and stays undoable."""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
from p1_s10_world import batches, table_hash, undo, undo_ok
from p1_s12_world import remap
from support.containers import PgServer, WorkDb

ROWS = 6000


def test_RT6_undo_of_a_batch_is_refused_after_an_older_batch_was_undone_while_it_was_done(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=60) as w:
        w.apply_ok(chunk_rows=500)
        assert remap(work_db, w.binding_id) > 0
        w.apply_ok(chunk_rows=500)
        [a, b] = w.batches()
        undo_ok(w.env, w.binding_id, a["batch_id"])
        after_a = table_hash(w.db)

        code, printed = undo(w.env, w.binding_id, b["batch_id"])

        assert code != 0, printed[-2000:]
        assert "Fix:" in printed and f"batch {a['batch_id']}" in printed, printed[-2000:]
        assert table_hash(w.db) == after_a
        by_id = {x["batch_id"]: x["status"] for x in batches(work_db, w.binding_id)}
        assert (by_id[a["batch_id"]], by_id[b["batch_id"]]) == ("undone", "done")


def test_RT6_a_batch_applied_after_an_older_one_was_undone_can_be_undone(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=60) as w:
        before = table_hash(w.db)
        w.apply_ok(chunk_rows=500)
        [a] = w.batches()
        undo_ok(w.env, w.binding_id, a["batch_id"])
        assert table_hash(w.db) == before
        assert remap(work_db, w.binding_id) > 0
        w.apply_ok(chunk_rows=500)
        b = [x for x in w.batches() if x["kind"] != "undo"][-1]

        undo_ok(w.env, w.binding_id, b["batch_id"])

        assert table_hash(w.db) == before
