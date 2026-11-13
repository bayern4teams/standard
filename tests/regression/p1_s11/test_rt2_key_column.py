"""RT-2 regression (evidence/P1-S09/REDTEAM.md): in-place correction of a column that is part of
the row key (a text primary key). The write history finds a row again by its key, so after the
update no row matched and the undo restored nothing. Such a column gets no in-place correction:
the suggestion says so, the confirmation and `apply` refuse it."""

from __future__ import annotations

import contextlib
import random
from pathlib import Path

import psycopg
from p1_s04_world import (
    PG_NAME,
    action_confirm_args,
    action_text,
    make_env,
    out,
    owner_run,
    pg_insert,
    pg_run,
    run_ok,
    writemode_confirm_args,
    writemode_text,
)
from p1_s09_world import FILLER, apply, dba_script, open_source, work_rows
from p1_s10_world import table_hash
from p1_s11_world import COL, Unit, confirm_typed, english, entities, exact, plant_units, spellings
from support.containers import PgServer, WorkDb


def test_RT2_a_column_in_the_row_key_gets_no_in_place_correction(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    raws = [r for base in ("alpha one", "beta two", "gamma three") for r in spellings(base)]
    with entities(refdb, "skill", [[english(f"std {i}")] for i in range(3)]) as ids:
        units: list[Unit] = [exact(spellings(b), e) for b, e in zip(
            ("alpha one", "beta two", "gamma three"), ids, strict=True)]  # fmt: skip
        with contextlib.ExitStack() as stack:
            db, login = open_source(stack, src_pg, "W")
            pg_run(db, [f'CREATE TABLE public.t ("{COL}" text PRIMARY KEY, note text)'])
            pg_insert(db, "public.t", [COL, "note"], [(r, FILLER) for r in raws])
            env = make_env(tmp_path, refdb, work_db, src_pg=db)
            run_ok(env, ["profile", "run", "--db", PG_NAME])
            run_ok(env, ["bindings", "suggest", "--db", PG_NAME])
            binding_id = confirm_typed(env, work_db, "skill")
            code, printed = owner_run(
                env, writemode_confirm_args(PG_NAME, "W"), writemode_text(PG_NAME, "W")
            )
            assert code == 0, printed[-2000:]

            suggested = run_ok(env, ["actions", "suggest", "--binding", str(binding_id)])
            assert "in_place_correction=false" in suggested, suggested

            code, printed = owner_run(
                env,
                action_confirm_args(binding_id, in_place=True),
                action_text(binding_id, in_place=True),
            )
            assert code != 0, f"`actions confirm --in-place` exited 0:\n{printed[-2000:]}"
            assert "Fix:" in printed, printed[-2000:]

            code, printed = owner_run(
                env,
                action_confirm_args(binding_id, in_place=False),
                action_text(binding_id, in_place=False),
            )
            assert code == 0, printed[-2000:]
            dba_script(env, db, work_db, binding_id, login)
            plant_units(work_db, binding_id, units, {r: 1 for r in raws})
            # An owner who set the flag in stdwork by hand: apply must still refuse.
            with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
                conn.execute(
                    "UPDATE work.column_action SET in_place_correction = true "
                    "WHERE binding_id = %s",
                    [binding_id],
                )
            before = table_hash(db)

            r = apply(env, binding_id)

            assert r.returncode != 0, f"`apply` exited 0:\n{out(r)}"
            assert "Fix:" in out(r), out(r)
            assert table_hash(db) == before
            assert not work_rows(
                work_db, "SELECT 1 FROM work.write_batch WHERE binding_id = %s", [binding_id]
            )
