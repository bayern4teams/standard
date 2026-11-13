"""RT-7 regression (evidence/P1-S09/REDTEAM.md): the skipped count of an in-place undo reported
every history row that was not put back, also the rows that already hold their old value (put
back by an interrupted undo). Only a row changed by someone else is skipped."""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
import p1_s11_world as s11
from p1_s04_world import noise
from p1_s10_world import reported_skipped, undo_ok
from support.containers import PgServer, WorkDb


def test_RT7_rows_that_already_hold_their_old_value_are_not_reported_as_skipped(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    n_exact, per_raw, reverted, manual = 8, 5, 4, 3
    names = [f"std {x}" for x in noise(rng, n_exact)]
    bases = noise(rng, n_exact)
    with s11.entities(refdb, "skill", [[s11.english(n)] for n in names]) as ids:
        units = [s11.exact(s11.spellings(b), e) for b, e in zip(bases, ids, strict=True)]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw
        ) as w:
            loaded = s11.source_rows(w.db)
            w.apply_ok(chunk_rows=200)
            applied = s11.source_rows(w.db)
            replaced = sorted(r for r in applied if applied[r][0] != loaded[r][0])
            picked = rng.sample(replaced, reverted + manual)
            with s09.connect(w.db, autocommit=True) as conn:
                for rid in picked[:reverted]:  # as an interrupted undo left them
                    conn.execute(
                        "UPDATE public.t SET skills = %s WHERE id = %s", [loaded[rid][0], rid]
                    )
                for rid in picked[reverted:]:  # changed by someone else
                    conn.execute(
                        "UPDATE public.t SET skills = %s WHERE id = %s", [f"manual {rid}", rid]
                    )

            printed = undo_ok(w.env, w.binding_id, w.batches()[0]["batch_id"])

            assert reported_skipped(work_db, printed) == manual
