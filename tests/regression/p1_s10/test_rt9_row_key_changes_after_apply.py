"""RT-9 regression (evidence/P1-S09/REDTEAM.md, round 2): the binding's `row_key` changes after an
in-place apply (a DBA re-keys the table and the profile stores the new key). The history holds the
row keys the batch was written with; the undo must use them, not the new key. It must never mark
the batch `undone` while rows still hold the written name."""

from __future__ import annotations

import random
from pathlib import Path

import p1_s11_world as s11
import psycopg
from p1_s10_world import batches, table_hash, undo
from support.containers import PgServer, WorkDb


def test_RT9_the_undo_uses_the_row_key_of_the_batch_not_the_current_one(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    # the second entity has two names (no unique name): its rows are kept, the first one's replaced
    sets = [[s11.english("canon a")], [s11.english("amb b one"), s11.english("amb b two")]]
    with s11.entities(refdb, "skill", sets) as ids:
        units = [s11.exact(["red one"], ids[0]), s11.exact(["green one"], ids[1])]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=20
        ) as w:
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=100)
            batch_id = w.batches()[0]["batch_id"]
            with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
                conn.execute(
                    "UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s",
                    [["id", "note"], w.binding_id],
                )

            code, printed = undo(w.env, w.binding_id, batch_id)

            statuses = [b["status"] for b in batches(work_db, w.binding_id)]
            assert code == 0, printed[-2000:]
            assert statuses == ["undone", "done"], statuses
            assert table_hash(w.db) == before, printed[-2000:]
