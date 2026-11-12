"""P1-S04 contract test T02 (20-phase-1.md P1-S04, "Mode R guard", D19): in mode R
`std writeback apply` exits non-zero with "database <name> is read-only (mode R); results stay in
stdwork", and the app user ran nothing but SELECT on the source database.

The app user of each test is created for it and could write (it owns the PostgreSQL table; it
holds the ClickHouse `W` grants), so only the guard keeps the source untouched. The user becomes
the app user after the owner has confirmed mode R, so everything it ran is the test's own marker
session and `std writeback apply`.

- PostgreSQL: pg_stat_activity is sampled while the command runs (a session that ends leaves the
  view); the marker session proves the sampling saw the user. The table's columns and rows are
  compared too, because a sample can miss a short statement.
- ClickHouse: system.query_log keeps every query of the user, also one refused before it starts;
  the marker query proves it does.
"""

from __future__ import annotations

import dataclasses
import random
import uuid
from pathlib import Path

import psycopg
from p1_s04_world import (
    ACTOR,
    CH_NAME,
    MODE_R,
    PG_NAME,
    PG_READ_ONLY,
    as_user,
    ch_client,
    ch_logins,
    ch_run,
    ch_skills_table,
    ch_source,
    chq,
    confirmed_binding,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_logins,
    pg_run,
    pg_sessions,
    pg_source,
    pg_table_state,
    source_db,
    writemode_confirm_args,
    writemode_text,
)
from support.cli import run_std
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb


def confirm_mode_r(env: Path, work: WorkDb, name: str) -> None:
    """The owner sets mode R (`std writemode confirm`, owner-only)."""
    code, printed = owner_run(env, writemode_confirm_args(name, "R"), writemode_text(name, "R"))
    assert code == 0, f"`std writemode confirm --mode R` exited {code}:\n{printed[-2000:]}"
    row = source_db(work, name)
    assert row["write_mode"] == "R", row
    confirmed = events(work, "writemode.confirm")
    assert len(confirmed) == 1, confirmed
    assert (confirmed[0]["actor"], confirmed[0]["actor_type"]) == (ACTOR, "human"), confirmed[0]


def test_P1_S04_T02_mode_R_postgres_apply_is_refused_and_only_selects_ran(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(user, password)], pg_source(src_pg, [(user, password)]) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.t (id int PRIMARY KEY, skills text)",
                f'ALTER TABLE public.t OWNER TO "{user}"',
            ],
        )
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        confirm_mode_r(env, work_db, PG_NAME)
        as_user(env, SRC_PG_NAME, user, password)
        before = pg_table_state(db, "t")

        marker = f"SELECT 'p1s04 marker {uuid.uuid4().hex}'"
        with (
            psycopg.connect(db.url(user, password, db.database), autocommit=True) as own,
            pg_sessions(db, user) as seen,
        ):
            own.execute(marker)  # type: ignore[arg-type]  # the test's own literal
            r = run_std(["writeback", "apply", "--binding", str(binding_id)], env)

        assert r.returncode != 0, f"`std writeback apply` in mode R exited 0:\n{out(r)}"
        assert MODE_R.format(PG_NAME) in (r.stdout + r.stderr), out(r)
        queries = {query for _, query in seen}
        assert marker in queries, f"the sampling of pg_stat_activity did not see {user}: {queries}"
        not_select = sorted(q for q in queries if q.strip() and not PG_READ_ONLY.match(q))
        assert not_select == [], f"the app user ran more than SELECT in mode R: {not_select}"
        assert pg_table_state(db, "t") == before, "the source table changed in mode R"


def test_P1_S04_T02_mode_R_clickhouse_apply_is_refused_and_only_selects_ran(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with ch_source(src_ch) as db, ch_logins(src_ch, 1) as [(user, password)]:
        ch_skills_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_ch=db)
        binding_id = confirmed_binding(env, work_db, CH_NAME, "t", "skills")
        ch_run(
            src_ch,
            [
                f"GRANT SELECT ON {chq(db.database)}.* TO {chq(user)}",
                f"GRANT ALTER ADD COLUMN ON {chq(db.database)}.t TO {chq(user)}",
                f"GRANT CREATE DICTIONARY ON std.* TO {chq(user)}",
                f"GRANT CREATE TABLE ON std.* TO {chq(user)}",
            ],
        )
        confirm_mode_r(env, work_db, CH_NAME)
        as_user(env, SRC_CH_NAME, user, password)

        marker = f"SELECT 'p1s04 marker {uuid.uuid4().hex}'"
        own = ch_client(dataclasses.replace(db, user=user, password=password))
        try:
            own.query(marker)
        finally:
            own.close()
        r = run_std(["writeback", "apply", "--binding", str(binding_id)], env)

        assert r.returncode != 0, f"`std writeback apply` in mode R exited 0:\n{out(r)}"
        assert MODE_R.format(CH_NAME) in (r.stdout + r.stderr), out(r)
        admin = ch_client(db)
        try:
            admin.command("SYSTEM FLUSH LOGS")
            ran = admin.query(
                "SELECT query_kind, query FROM system.query_log "
                "WHERE user = {u:String} AND type IN ('QueryStart', 'ExceptionBeforeStart')",
                parameters={"u": user},
            ).result_rows
            columns = admin.query(
                "SELECT name, type FROM system.columns WHERE database = {d:String} "
                "AND table = 't' ORDER BY position",
                parameters={"d": db.database},
            ).result_rows
        finally:
            admin.close()
        assert any(marker in query for _, query in ran), (
            f"system.query_log holds no query of {user}: {ran}"
        )
        not_select = sorted((kind, query) for kind, query in ran if kind != "Select")
        assert not_select == [], f"the app user ran more than SELECT in mode R: {not_select}"
        assert [tuple(c) for c in columns] == [("id", "UInt64"), ("skills", "String")], columns
