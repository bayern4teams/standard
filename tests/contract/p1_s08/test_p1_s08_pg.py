"""P1-S08 contract test T04 and the other checks of the PostgreSQL plan (20-phase-1.md P1-S08).

`std writeback plan --binding ID` prints, and writes to `./writeback-plans/<db>/<binding>.sql`,
the exact statements of the plan for the database's write mode, identifiers quoted. In mode D the
DBA runs the script as the superuser; the app user then runs `std writeback apply`. Before the
script, `apply` fails with an error that names the missing column and the plan command.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from p1_s04_world import PG_NAME, as_user, make_env, noise, pg_insert, pg_logins, pg_run, pg_source
from p1_s08_world import (
    norm_sql,
    pg_columns,
    pg_expected,
    pg_has_column_privilege,
    pg_has_table_privilege,
    pg_run_script,
    pg_scalar,
    prepare,
    run_apply,
    run_plan,
)
from support.containers import SRC_PG_NAME, PgServer, WorkDb

PLAN_COMMAND = "std writeback plan"


def skills_table(db: PgServer, r: random.Random, *, arrays: bool = False) -> None:
    """`public.t (id int PRIMARY KEY, skills text)` with 30 generated rows."""
    pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
    words = noise(r, 30)
    cells = [json.dumps(words[i : i + 2]) for i in range(0, 30, 2)] if arrays else words
    pg_insert(db, "public.t", ["id", "skills"], list(enumerate(cells, 1)))


def test_P1_S08_T04_mode_d_plan_is_exact_and_apply_needs_the_dba_script(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        skills_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "D")
        as_user(env, SRC_PG_NAME, app, password)

        script, _ = run_plan(env, PG_NAME, binding_id)
        want = pg_expected("public", "t", "skills", app, db.database, mode="D")
        assert norm_sql(script) == want, f"plan file:\n{script}\nexpected statements:\n{want}"

        # Before the DBA script: apply fails, names the missing column and the plan command, and
        # changes nothing.
        code, printed = run_apply(env, binding_id)
        assert code != 0, f"`apply` before the DBA script exited 0:\n{printed}"
        assert "skills_std_id" in printed, f"the missing column is not named:\n{printed}"
        assert PLAN_COMMAND in printed, f"the plan command is not named:\n{printed}"
        assert pg_columns(db, "public", "t") == [("id", "integer"), ("skills", "text")]

        # The DBA runs the script as superuser; the grants of mode D are all the app user has.
        pg_run_script(db, script)
        assert pg_columns(db, "public", "t") == [
            ("id", "integer"),
            ("skills", "text"),
            ("skills_std_id", "bigint"),
            ("skills_std_status", "text"),
        ]
        privilege = {
            "SELECT": pg_has_table_privilege(db, app, "public", "t", "SELECT"),
            "INSERT": pg_has_table_privilege(db, app, "public", "t", "INSERT"),
            "DELETE": pg_has_table_privilege(db, app, "public", "t", "DELETE"),
            "UPDATE id": pg_has_column_privilege(db, app, "public", "t", "skills_std_id", "UPDATE"),
            "UPDATE status": pg_has_column_privilege(
                db, app, "public", "t", "skills_std_status", "UPDATE"
            ),
            "UPDATE skills": pg_has_column_privilege(db, app, "public", "t", "skills", "UPDATE"),
        }
        assert privilege == {
            "SELECT": True,
            "INSERT": False,
            "DELETE": False,
            "UPDATE id": True,
            "UPDATE status": True,
            "UPDATE skills": False,  # in-place correction is not confirmed
        }, privilege
        assert pg_scalar(
            db, "SELECT has_database_privilege(%s, %s, 'TEMPORARY')", [app, db.database]
        )
        options = pg_scalar(
            db, "SELECT reloptions::text FROM pg_class WHERE oid = 'public.t'::regclass"
        )
        assert options is not None
        for setting in ("autovacuum_vacuum_scale_factor=0", "autovacuum_vacuum_threshold=10000"):
            assert setting in str(options), f"reloptions {options}"

        # Now apply, run as the restricted app user, works.
        code, printed = run_apply(env, binding_id)
        assert code == 0, f"`apply` after the DBA script exited {code}:\n{printed}"
        assert pg_scalar(db, "SELECT count(*) FROM public.t") == 30
        assert pg_scalar(db, "SELECT count(skills_std_id) FROM public.t") == 0  # no mapping yet


def test_P1_S08_in_place_confirmed_adds_the_update_grant_on_the_value_column(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        skills_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "D", in_place=True)
        as_user(env, SRC_PG_NAME, app, password)

        script, _ = run_plan(env, PG_NAME, binding_id)
        want = pg_expected("public", "t", "skills", app, db.database, mode="D", in_place=True)
        assert norm_sql(script) == want, f"plan file:\n{script}\nexpected statements:\n{want}"
        pg_run_script(db, script)
        assert pg_has_column_privilege(db, app, "public", "t", "skills", "UPDATE")


def test_P1_S08_multi_value_binding_uses_array_types(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        skills_table(db, rng, arrays=True)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "D", fmt="json_array")
        as_user(env, SRC_PG_NAME, app, password)

        script, _ = run_plan(env, PG_NAME, binding_id)
        want = pg_expected("public", "t", "skills", app, db.database, mode="D", multi=True)
        assert norm_sql(script) == want, f"plan file:\n{script}\nexpected statements:\n{want}"
        pg_run_script(db, script)
        assert pg_columns(db, "public", "t")[2:] == [
            ("skills_std_id", "ARRAY"),
            ("skills_std_status", "ARRAY"),
        ]


def test_P1_S08_mode_w_plan_has_the_alter_and_no_grant(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        skills_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "W")

        script, _ = run_plan(env, PG_NAME, binding_id)
        first = pg_expected("public", "t", "skills", "unused", db.database, mode="W")
        assert norm_sql(script).startswith(first), f"plan file:\n{script}"
        assert "GRANT" not in norm_sql(script).upper(), f"mode W is the app's own: {script}"
        pg_run_script(db, script)
        assert [c[0] for c in pg_columns(db, "public", "t")] == [
            "id",
            "skills",
            "skills_std_id",
            "skills_std_status",
        ]
