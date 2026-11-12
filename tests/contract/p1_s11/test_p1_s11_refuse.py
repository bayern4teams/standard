"""P1-S11 contract test T05: in-place correction on a table without a row key is refused
(20-phase-1.md P1-S11, T05; P1-S04 T03; #128).

`std actions confirm --in-place` refuses it with the #128 message (P1-S04 T03). The same refusal
holds at `apply`: if the stdwork row of the column action says `in_place_correction = true` for
a table that has no row key (edited by hand, or confirmed before the key was dropped), `apply`
refuses with the #128 message and the column keeps every value (no row key, no history row, no
way to undo).
"""

from __future__ import annotations

import random
from pathlib import Path

import psycopg
from p1_s04_world import (
    NO_KEY,
    action_confirm_args,
    action_text,
    column_action,
    events,
    noise,
    owner_run,
)
from p1_s11_world import Unit, english, entities, source_rows, spellings, world
from support.containers import PgServer, WorkDb


def test_P1_S11_T05_a_table_without_a_row_key_is_refused_and_the_column_is_unchanged(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    names = [f"std {w}" for w in noise(rng, 8)]
    bases = noise(rng, 8)
    with entities(refdb, "skill", [[english(n)] for n in names]) as ids:
        units = [
            Unit(spellings(b), "resolved", "exact", e) for b, e in zip(bases, ids, strict=True)
        ]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=3,
            in_place=False, keyed=False,
        ) as w:  # fmt: skip
            # The owner asks for in-place correction: refused with the #128 message, nothing stored.
            before = column_action(work_db, w.binding_id)
            code, printed = owner_run(
                w.env,
                action_confirm_args(w.binding_id, in_place=True),
                action_text(w.binding_id, in_place=True),
            )
            assert code != 0, (
                f"`std actions confirm --in-place` without a row key exited 0:\n{printed}"
            )
            assert NO_KEY in printed, printed[-2000:]
            assert column_action(work_db, w.binding_id) == before
            assert [e["subject_id"] for e in events(work_db, "action.confirm")] == [
                str(w.binding_id)
            ]  # only the confirmation of the ID columns

            # The action row says in-place anyway.
            with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
                conn.execute(
                    "UPDATE work.column_action SET in_place_correction = true "
                    "WHERE binding_id = %s",
                    [w.binding_id],
                )

            r = w.apply()

            assert r.returncode != 0, (
                f"`std writeback apply` exited 0 for in-place without a key:\n{w.printed[-1]}"
            )
            assert NO_KEY in w.printed[-1], w.printed[-1][-2000:]
            # No value changed, no history was written.
            assert {rid: row[0] for rid, row in source_rows(w.db).items()} == w.originals
            assert w.history() == []
