"""RT-2 regression, second half (evidence/P1-S09/REDTEAM.md): an undo that restored nothing while
rows were skipped must not mark the batch `undone` (the batch could not be retried). It exits
non-zero, says how to fix it, and leaves the batch `done` and no undo batch."""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
import p1_s11_world as s11
from p1_s04_world import noise
from p1_s10_world import batches, table_hash, undo
from support.containers import PgServer, WorkDb


def test_RT2_an_undo_that_restores_no_row_is_refused_and_the_batch_stays_done(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    n_exact, per_raw = 6, 4
    names = [f"std {x}" for x in noise(rng, n_exact)]
    bases = noise(rng, n_exact)
    with s11.entities(refdb, "skill", [[s11.english(n)] for n in names]) as ids:
        units = [s11.exact(s11.spellings(b), e) for b, e in zip(bases, ids, strict=True)]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw
        ) as w:
            w.apply_ok(chunk_rows=200)
            with s09.connect(w.db, autocommit=True) as conn:  # every replaced row changed by hand
                conn.execute(
                    "UPDATE public.t SET skills = 'manual ' || id WHERE skills = ANY(%s)", [names]
                )
            after = table_hash(w.db)

            code, printed = undo(w.env, w.binding_id, w.batches()[0]["batch_id"])

            assert code != 0, f"the undo exited 0:\n{printed[-2000:]}"
            assert "Fix:" in printed, printed[-2000:]
            assert [(b["kind"], b["status"]) for b in batches(work_db, w.binding_id)] == [
                ("in_place", "done")
            ]
            assert table_hash(w.db) == after
