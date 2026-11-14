"""RT-10 regression (evidence/P1-S09/REDTEAM.md, round 2): the written name of an in-place batch is
also a raw spelling of the same entity (the canonical casing). The undo over several chunks left
rows holding the written name and still marked the batch `undone`; the result must not depend on
the chunk size."""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
import p1_s11_world as s11
from p1_s10_world import batches, table_hash, undo_ok
from support.containers import PgServer, WorkDb


def test_RT10_the_undo_gives_the_table_back_whatever_the_chunk_size(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    per_raw = 300
    with s11.entities(refdb, "skill", [[s11.english("ALPHA ONE")]]) as ids:
        units = [s11.exact(["alpha one", "ALPHA ONE"], ids[0])]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw
        ) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=per_raw)  # 300 rows per chunk: the table spans several chunks
            batch_id = w.batches()[0]["batch_id"]
            with s09.connect(w.db, autocommit=True) as conn:
                low_applied = conn.execute(
                    "SELECT count(*) FROM public.t WHERE skills = 'alpha one'"
                ).fetchone()[0]
            assert low_applied == 0  # premise: apply replaced every `alpha one`

            printed = undo_ok(w.env, w.binding_id, batch_id)

            with s09.connect(w.db, autocommit=True) as conn:
                [(low,)] = conn.execute(
                    "SELECT count(*) FROM public.t WHERE skills = 'alpha one'"
                ).fetchall()
                [(up,)] = conn.execute(
                    "SELECT count(*) FROM public.t WHERE skills = 'ALPHA ONE'"
                ).fetchall()
            assert (low, up) == (per_raw, per_raw), printed[-2000:]  # as loaded
            assert table_hash(w.db) == before, printed[-2000:]
            assert [(b["kind"], b["status"]) for b in batches(work_db, w.binding_id)] == [
                ("in_place", "undone"),
                ("undo", "done"),
            ]
