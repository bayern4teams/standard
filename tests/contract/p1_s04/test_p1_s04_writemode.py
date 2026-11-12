"""P1-S04 contract test T01 (20-phase-1.md P1-S04, "Write-mode detection", D19):
`std writemode detect --db NAME` stores `W` or `D` in `work.source_db.write_mode_detected`.

- PostgreSQL: the app user owns every bound table, or is a member of the owner role -> `W`;
  otherwise `D`.
- ClickHouse: `ALTER ADD COLUMN` on the bound tables plus `CREATE DICTIONARY` and `CREATE TABLE`
  on database `std` -> `W`; otherwise `D`.
- `R` is never detected, and `write_mode` is set only by the owner (`std writemode confirm`,
  owner-only, records `writemode.confirm`).
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s04_world import (
    ACTOR,
    CH_NAME,
    OWNER_ONLY,
    PG_NAME,
    as_user,
    ch_logins,
    ch_run,
    ch_skills_table,
    ch_source,
    chq,
    confirm_binding,
    confirmed_binding,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_logins,
    pg_run,
    pg_source,
    run_ok,
    source_db,
    writemode_confirm_args,
    writemode_text,
)
from support.cli import run_std
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb


def pg_table(db: PgServer, table: str, r: random.Random) -> None:
    pg_run(db, [f"CREATE TABLE public.{table} (id int PRIMARY KEY, skills text)"])
    pg_insert(db, f"public.{table}", ["id", "skills"], list(enumerate(noise(r, 30), 1)))


def detected(env: Path, work: WorkDb, name: str) -> str | None:
    """`std writemode detect --db <name>`, then the stored result. Detection alone never sets the
    mode the app works in: that is the owner's `std writemode confirm`."""
    run_ok(env, ["writemode", "detect", "--db", name])
    row = source_db(work, name)
    assert row["write_mode"] is None, f"detect set write_mode to {row['write_mode']!r}"
    assert events(work, "writemode.confirm") == []
    mode: str | None = row["write_mode_detected"]
    return mode


# --------------------------------------------------------------------------- PostgreSQL


def test_P1_S04_T01_postgres_table_owner_detects_W(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(owner, password)], pg_source(src_pg, [(owner, password)]) as db:
        pg_table(db, "t", rng)
        pg_run(db, [f'ALTER TABLE public.t OWNER TO "{owner}"'])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        as_user(env, SRC_PG_NAME, owner, password)
        assert detected(env, work_db, PG_NAME) == "W"


def test_P1_S04_T01_postgres_member_of_the_owner_role_detects_W(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`pg_has_role(current_user, tableowner, 'MEMBER')`."""
    with pg_logins(src_pg, 2) as logins, pg_source(src_pg, logins) as db:
        (owner, _), (member, password) = logins
        pg_table(db, "t", rng)
        pg_run(db, [f'ALTER TABLE public.t OWNER TO "{owner}"', f'GRANT "{owner}" TO "{member}"'])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        as_user(env, SRC_PG_NAME, member, password)
        assert detected(env, work_db, PG_NAME) == "W"


def test_P1_S04_T01_postgres_select_and_column_update_detects_D(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_logins(src_pg, 1) as [(user, password)], pg_source(src_pg, [(user, password)]) as db:
        pg_table(db, "t", rng)
        pg_run(
            db,
            [
                f'GRANT SELECT ON public.t TO "{user}"',
                f'GRANT UPDATE (skills) ON public.t TO "{user}"',
            ],
        )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        as_user(env, SRC_PG_NAME, user, password)
        assert detected(env, work_db, PG_NAME) == "D"


def test_P1_S04_T01_postgres_owner_of_one_of_two_bound_tables_detects_D(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`W` needs every bound table: the app user owns `t` and may only read `u`."""
    with pg_logins(src_pg, 1) as [(user, password)], pg_source(src_pg, [(user, password)]) as db:
        pg_table(db, "t", rng)
        pg_table(db, "u", rng)
        pg_run(
            db,
            [f'ALTER TABLE public.t OWNER TO "{user}"', f'GRANT SELECT ON public.u TO "{user}"'],
        )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        confirm_binding(env, work_db, "u", "skills")
        as_user(env, SRC_PG_NAME, user, password)
        assert detected(env, work_db, PG_NAME) == "D"


# --------------------------------------------------------------------------- ClickHouse


def ch_detected(
    refdb: PgServer,
    src_ch: ChServer,
    work: WorkDb,
    folder: Path,
    r: random.Random,
    grants: list[str],
) -> str | None:
    """The detected mode of a ClickHouse app user that may read the source database and holds
    `grants` (`{db}` is the source database, `{user}` the user)."""
    with ch_source(src_ch) as db, ch_logins(src_ch, 1) as [(user, password)]:
        ch_skills_table(db, r)
        env = make_env(folder, refdb, work, src_ch=db)
        confirmed_binding(env, work, CH_NAME, "t", "skills")
        ch_run(
            src_ch,
            [
                g.format(db=chq(db.database), user=chq(user))
                for g in ["GRANT SELECT ON {db}.* TO {user}", *grants]
            ],
        )
        as_user(env, SRC_CH_NAME, user, password)
        return detected(env, work, CH_NAME)


def test_P1_S04_T01_clickhouse_full_grants_detect_W(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    grants = [
        "GRANT ALTER ADD COLUMN ON {db}.t TO {user}",
        "GRANT CREATE DICTIONARY ON std.* TO {user}",
        "GRANT CREATE TABLE ON std.* TO {user}",
    ]
    assert ch_detected(refdb, src_ch, work_db, tmp_path, rng, grants) == "W"


def test_P1_S04_T01_clickhouse_read_only_user_detects_D(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    assert ch_detected(refdb, src_ch, work_db, tmp_path, rng, []) == "D"


def test_P1_S04_T01_clickhouse_alter_without_create_on_std_detects_D(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`W` needs all three grants: `ALTER ADD COLUMN` on the table alone is not enough."""
    grants = ["GRANT ALTER ADD COLUMN ON {db}.t TO {user}"]
    assert ch_detected(refdb, src_ch, work_db, tmp_path, rng, grants) == "D"


# --------------------------------------------------------------------------- confirm


def test_P1_S04_writemode_confirm_is_owner_only_and_recorded_as_human(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`std writemode confirm --mode X` (owner-only, 02 §4) sets `write_mode` and records
    `writemode.confirm`."""
    with pg_source(src_pg) as db:
        pg_table(db, "t", rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        args = writemode_confirm_args(PG_NAME, "D")

        # Without a terminal: exit 3, the plan's message, and nothing changed.
        r = run_std(args, env)
        assert r.returncode == 3, f"exit {r.returncode} without a TTY, not 3:\n{out(r)}"
        assert OWNER_ONLY in (r.stdout + r.stderr), out(r)
        assert source_db(work_db, PG_NAME)["write_mode"] is None
        assert events(work_db, "writemode.confirm") == []

        # A terminal, but another text than the printed one: not confirmed.
        code, printed = owner_run(env, args, writemode_text(PG_NAME, "D"), answer="yes")
        assert code != 0, f"a wrong confirmation exited 0:\n{printed[-2000:]}"
        assert source_db(work_db, PG_NAME)["write_mode"] is None
        assert events(work_db, "writemode.confirm") == []

        # A terminal and the exact text.
        code, printed = owner_run(env, args, writemode_text(PG_NAME, "D"))
        assert code == 0, f"confirm under a pseudo-terminal exited {code}:\n{printed[-2000:]}"
    row = source_db(work_db, PG_NAME)
    assert row["write_mode"] == "D", row
    confirmed = events(work_db, "writemode.confirm")
    assert len(confirmed) == 1, confirmed
    assert (confirmed[0]["actor"], confirmed[0]["actor_type"]) == (ACTOR, "human"), confirmed[0]
    assert row["write_mode_event_id"] == confirmed[0]["event_id"], row
