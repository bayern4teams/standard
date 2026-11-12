"""RT-11 regression (evidence/P1-S04/REDTEAM.md): `std actions confirm` on a binding that is no
longer confirmed must fail (design.md D8: nothing runs on a binding that is not confirmed)."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "contract" / "p1_s04"))

from p1_s04_world import (  # noqa: E402
    PG_NAME,
    action_confirm_args,
    action_text,
    column_action,
    confirmed_binding,
    events,
    make_env,
    noise,
    owner_run,
    pg_insert,
    pg_run,
    pg_source,
    run_ok,
)
from support.containers import PgServer, WorkDb  # noqa: E402


def test_RT11_confirm_action_on_a_rejected_binding_fails(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        run_ok(env, ["actions", "suggest", "--binding", str(binding_id)])
        suggested = column_action(work_db, binding_id)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET status = 'rejected' WHERE binding_id = %s",
                [binding_id],
            )
        code, printed = owner_run(
            env,
            action_confirm_args(binding_id, in_place=True),
            action_text(binding_id, in_place=True),
        )
    assert code != 0, f"`std actions confirm` on a rejected binding exited 0:\n{printed[-2000:]}"
    assert "binding not confirmed" in printed, printed[-2000:]
    assert column_action(work_db, binding_id) == suggested
    assert events(work_db, "action.confirm") == []
