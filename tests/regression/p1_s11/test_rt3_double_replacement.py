"""RT-3 regression (evidence/P1-S09/REDTEAM.md): the name written for entity A equals an exact
spelling of entity B. A row the UPDATE moved to a later block was matched again by its new value
and replaced a second time in the same apply (wrong entity ID, history of the first hop only, so
the undo could not restore it). A name that is the spelling of another key must not be written."""

from __future__ import annotations

import random
from pathlib import Path

from p1_s10_world import table_hash, undo_ok
from p1_s11_world import Unit, english, entities, exact, source_rows, world
from support.containers import PgServer, WorkDb

PER_RAW = 2000


def test_RT3_a_name_equal_to_another_spelling_is_not_replaced_twice(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    sets = [[english("beta one")], [english("gamma one")]]
    with entities(refdb, "skill", sets) as (e0, e1):
        units: list[Unit] = [exact(["alpha one"], e0), exact(["beta one"], e1)]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=PER_RAW
        ) as w:
            before = table_hash(w.db)

            w.apply_ok(chunk_rows=100)

            rows = source_rows(w.db)
            wrong = [
                f"id {rid}: loaded {w.originals[rid]!r}, now {row[:3]}"
                for rid, row in rows.items()
                if row[1] != (e0 if w.originals[rid] == "alpha one" else e1)
            ]
            assert not wrong, f"{len(wrong)} rows have another entity's ID, first: {wrong[:3]}"
            assert {row[0] for rid, row in rows.items() if w.originals[rid] == "beta one"} == {
                "gamma one"
            }, "the spelling that has a unique name must still be replaced"
            [batch] = w.batches()

            undo_ok(w.env, w.binding_id, batch["batch_id"])

            assert table_hash(w.db) == before, "the undo did not give the table back"
