"""P0-S16 contract tests T03, T04, T05: read-only profiling, permissions, memory (10-phase-0.md
P0-S16; design.md D12; 03 §10).

T03 proves that a profile run writes nothing to the source database, by the method of 03 §10:
PostgreSQL `pg_stat_user_tables` write counters and `information_schema.columns` before and after,
ClickHouse `system.query_log` write kinds of the app's user during the run. The run uses users
that could write, so the proof does not come from the permissions.
T04 profiles with a user that has only SELECT, then with one lacking SELECT on one table.
T05 measures the peak RSS of `std profile run` over a column of 2,000,000 distinct 100-byte values.

Fixture tables are generated from the run seed (`STD_TEST_SEED`, printed in the pytest header).
`standard.*` is never imported (03 §2).
"""

from __future__ import annotations

import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from clickhouse_connect.driver.exceptions import DatabaseError as ChDatabaseError
from p0_s16_profile import (
    CH_NAME,
    PG_NAME,
    PgCol,
    ch_client,
    ch_create,
    ch_database,
    ch_expected,
    ch_main_columns,
    ch_simple_columns,
    ch_user,
    chq,
    count_problems,
    done_run,
    env_for,
    latest_run,
    out,
    pg_create,
    pg_database,
    pg_expected,
    pg_main_columns,
    pg_role,
    pg_simple_columns,
    profile,
    profile_ok,
    profile_rows,
    wait_until,
)
from psycopg import sql
from support.cli import REPO, TIMEOUT_S, child_env
from support.containers import ChServer, PgServer, WorkDb
from support.evidence import save_json, save_sql

# --------------------------------------------------------------------------- T03

PG_WRITE_COUNTERS = (
    "SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
    "ORDER BY schemaname, relname"
)
PG_COLUMNS = (
    "SELECT table_schema, table_name, column_name, data_type, ordinal_position "
    "FROM information_schema.columns "
    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2, 5"
)
PG_OTHER_BACKENDS = (
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
    "AND pid <> pg_backend_pid()"
)
# 03 §10: the query kinds that write.
CH_WRITE_KINDS = ("Insert", "Alter", "Create", "Drop", "Delete")
# Every query of the app's user: the user is created for this run only.
CH_QUERY_KINDS = (
    "SELECT query_kind, count() FROM system.query_log WHERE user = {u:String} GROUP BY query_kind"
)
CH_COLUMNS = (
    "SELECT table, name, type, position FROM system.columns WHERE database = {db:String} "
    "ORDER BY table, position"
)


def _pg_snapshot(db: PgServer) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        return (
            [tuple(r) for r in conn.execute(PG_WRITE_COUNTERS).fetchall()],
            [tuple(r) for r in conn.execute(PG_COLUMNS).fetchall()],
        )


def _pg_quiet(db: PgServer) -> bool:
    """True when no other backend is connected to the database (the app's sessions ended, so their
    statistics are flushed)."""
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        row = conn.execute(PG_OTHER_BACKENDS).fetchone()
    return row is not None and row[0] == 0


def _pg_stable(db: PgServer) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """A snapshot that is unchanged one second later (the statistics are flushed)."""
    wait_until(lambda: _pg_quiet(db), "the other sessions on the source database to end")
    snap = _pg_snapshot(db)
    for _ in range(60):
        time.sleep(1)
        again = _pg_snapshot(db)
        if again == snap:
            return snap
        snap = again
    raise AssertionError("pg_stat_user_tables kept changing for 60 s")


def test_P0_S16_T03_source_unchanged_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    with pg_database(src_pg) as db:
        main, _ = pg_main_columns(rng)
        other = pg_simple_columns(rng, rng.randint(50, 150))
        pg_create(db, "public", "t_main", main)
        pg_create(db, "public", "t_other", other)
        inserted = {
            ("public", "t_main"): len(main[0].values),
            ("public", "t_other"): len(other[0].values),
        }

        def flushed() -> bool:  # the fixture's own inserts are visible in the counters
            counters, _ = _pg_snapshot(db)
            return {(s, t): ins for s, t, ins, _, _ in counters} == inserted

        wait_until(flushed, "the fixture inserts in pg_stat_user_tables")
        before = _pg_stable(db)

        # src_admin is the container's superuser: the app could write; the counters prove it
        # did not.
        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
        assert got, "the profile run wrote no profile_column rows, so it read nothing"
        after = _pg_stable(db)
    assert after[0] == before[0], (
        f"pg_stat_user_tables write counters changed:\nbefore {before[0]}\nafter  {after[0]}"
    )
    assert after[1] == before[1], "information_schema.columns changed during the profile run"
    save_sql(
        "t03_postgres_write_counters",
        PG_WRITE_COUNTERS,
        [[i, ins, upd, dele] for i, (_, _, ins, upd, dele) in enumerate(after[0])],
    )


def test_P0_S16_T03_source_unchanged_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    with ch_database(src_ch) as db:
        main, _ = ch_main_columns(rng)
        admin = ch_client(db)
        try:
            ch_create(admin, db.database, "t_main", main)
            ch_create(admin, db.database, "t_other", ch_simple_columns(rng, rng.randint(50, 150)))
            columns_before = admin.query(CH_COLUMNS, parameters={"db": db.database}).result_rows
            # A user that may write to the database (ALL), so the proof does not come from its
            # rights; SELECT on system.parts for the row counts of step 3.
            grants = ["GRANT ALL ON {db}.* TO {user}", "GRANT SELECT ON system.parts TO {user}"]
            with ch_user(db, grants) as app:
                profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=app), CH_NAME)
                _, got = done_run(work_db, CH_NAME)
                admin.command("SYSTEM FLUSH LOGS")
                kinds = dict(admin.query(CH_QUERY_KINDS, parameters={"u": app.user}).result_rows)
            columns_after = admin.query(CH_COLUMNS, parameters={"db": db.database}).result_rows
        finally:
            admin.close()
    assert got, "the profile run wrote no profile_column rows, so it read nothing"
    assert kinds.get("Select", 0) > 0, (
        f"system.query_log has no Select of the app's user during the run ({kinds}): the log "
        "did not capture the run, so it proves nothing"
    )
    writes = {k: n for k, n in kinds.items() if k in CH_WRITE_KINDS}
    assert writes == {}, f"the profile run sent write queries: {writes}"
    assert columns_after == columns_before, "system.columns changed during the profile run"
    save_sql("t03_clickhouse_query_kinds", CH_QUERY_KINDS, sorted(kinds.items()))


# --------------------------------------------------------------------------- T04

DENIED = "error: permission denied"  # 10-phase-0.md P0-S16 T04


def _pg_tables(r: random.Random) -> dict[tuple[str, str], list[PgCol]]:
    return {
        ("public", t): pg_simple_columns(r, r.randint(20, 80))
        for t in ("t_ok1", "t_ok2", "t_denied")
    }


def _grant(privilege: str, table: str) -> Any:
    def build(role: sql.Identifier) -> sql.Composable:
        return sql.SQL("GRANT {} ON public.{} TO {}").format(
            sql.SQL(privilege), sql.Identifier(table), role
        )

    return build


def _usage(role: sql.Identifier) -> sql.Composable:
    return sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role)


def test_P0_S16_T04_select_only_and_one_denied_table_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    tables = _pg_tables(rng)
    names = [t for _, t in tables]
    with pg_database(src_pg) as db:
        for (schema, table), cols in tables.items():
            pg_create(db, schema, table, cols)
        expected = pg_expected(db, tables)

        # 1. A user with only SELECT (no TEMP, no CREATE: PUBLIC has no rights on the database).
        with pg_role(db, [_usage, *(_grant("SELECT", t) for t in names)]) as user:
            profile_ok(env_for(tmp_path / "env1", refdb, work_db, pg=user), PG_NAME)
        _, got = done_run(work_db, PG_NAME)
        problems = count_problems(got, expected)
        assert not problems, "SELECT-only user:\n" + "\n".join(problems)

        # 2. No SELECT on t_denied. REFERENCES keeps its columns in information_schema.columns,
        # which lists only columns the user has some privilege on (progress.md question 4).
        grants = [_usage, _grant("SELECT", "t_ok1"), _grant("SELECT", "t_ok2")]
        with pg_role(db, [*grants, _grant("REFERENCES", "t_denied")]) as user:
            with psycopg.connect(user.admin_url(db.database), autocommit=True) as conn:
                visible = conn.execute(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 't_denied'"
                ).fetchone()
                assert visible is not None and visible[0] > 0, "Given: t_denied is not discovered"
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute("SELECT 1 FROM public.t_denied")
            r = profile(env_for(tmp_path / "env2", refdb, work_db, pg=user), PG_NAME)
    _check_denied(work_db, PG_NAME, r, expected, ("public", "t_denied"))


def test_P0_S16_T04_select_only_and_one_denied_table_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    with ch_database(src_ch) as db:
        tables = {
            t: ch_simple_columns(rng, rng.randint(20, 80)) for t in ("t_ok1", "t_ok2", "t_denied")
        }
        admin = ch_client(db)
        try:
            for table, cols in tables.items():
                ch_create(admin, db.database, table, cols)
            expected = ch_expected(admin, db.database, tables)
        finally:
            admin.close()
        parts = "GRANT SELECT ON system.parts TO {user}"  # the row counts of step 3

        # 1. A user with only SELECT.
        with ch_user(db, ["GRANT SELECT ON {db}.* TO {user}", parts]) as user:
            profile_ok(env_for(tmp_path / "env1", refdb, work_db, ch=user), CH_NAME)
        _, got = done_run(work_db, CH_NAME)
        problems = count_problems(got, expected)
        assert not problems, "SELECT-only user:\n" + "\n".join(problems)

        # 2. No SELECT on t_denied; SHOW COLUMNS keeps it in system.columns.
        grants = [
            "GRANT SELECT ON {db}.t_ok1 TO {user}",
            "GRANT SELECT ON {db}.t_ok2 TO {user}",
            "GRANT SHOW COLUMNS ON {db}.t_denied TO {user}",
            parts,
        ]
        with ch_user(db, grants) as user:
            client = ch_client(user, user=user.user, password=user.password)
            try:
                visible = client.query(
                    "SELECT count() FROM system.columns WHERE database = {db:String} "
                    "AND table = 't_denied'",
                    parameters={"db": db.database},
                ).result_rows[0][0]
                assert visible > 0, "Given: t_denied is not discovered"
                with pytest.raises(ChDatabaseError, match="ACCESS_DENIED"):
                    client.query("SELECT 1 FROM t_denied")  # in the user's database
            finally:
                client.close()
            r = profile(env_for(tmp_path / "env2", refdb, work_db, ch=user), CH_NAME)
    _check_denied(work_db, CH_NAME, r, expected, (db.database, "t_denied"))


def _check_denied(
    work_db: WorkDb,
    name: str,
    r: subprocess.CompletedProcess[str],
    expected: dict[tuple[str, str, str], dict[str, int]],
    denied: tuple[str, str],
) -> None:
    """The run reports the denied table as `error: permission denied` (in profile_run.error,
    progress.md question 4) and completes the other tables."""
    run = latest_run(work_db, name)
    assert run["finished_at"] is not None and run["status"] != "running", (
        f"profile_run {run['run_id']} did not finish ({run['status']}); command output:\n{out(r)}"
    )
    error = run["error"] or ""
    assert DENIED in error and denied[1] in error, (
        f"profile_run.error {run['error']!r} does not report {denied[1]} as {DENIED!r}; "
        f"command output:\n{out(r)}"
    )
    got = profile_rows(work_db, run["run_id"])
    leaked = sorted(k for k in got if k[:2] == denied)
    assert not leaked, f"profile_column has rows for the denied table: {leaked}"
    others = {k: v for k, v in expected.items() if k[:2] != denied}
    problems = count_problems(got, others)
    assert not problems, "the other tables:\n" + "\n".join(problems)
    save_json("t04_" + name, {"run": run["run_id"], "status": run["status"], "columns": len(got)})


# --------------------------------------------------------------------------- T05

N_BIG = 2_000_000  # 10-phase-0.md P0-S16 T05
VALUE_BYTES = 100
# "< 500 MB", read as decimal megabytes (the stricter of MB and MiB), as P0-S09 T04 reads "2 GB".
RSS_LIMIT_BYTES = 500_000_000

# The peak RSS as GNU time reports it ("Maximum resident set size"): getrusage(RUSAGE_CHILDREN)
# .ru_maxrss of a wrapper process, in KiB on Linux, the largest of the waited descendants (uv and
# the std process). The plan says `/usr/bin/time -v`, which the cloud does not have; this is the
# same kernel number (owner question 6, as P0-S10 T05; progress.md question 7).
RSS_WRAPPER = (
    "import resource, subprocess, sys\n"
    "rc = subprocess.run(sys.argv[1:]).returncode\n"
    "kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
    "print(f'MAXRSS_KB={kb}', file=sys.stderr)\n"
    "sys.exit(rc)\n"
)
MAXRSS = re.compile(r"MAXRSS_KB=(\d+)")


def _profile_rss(env: Path, name: str) -> tuple[subprocess.CompletedProcess[str], int]:
    """`std profile run --db name` as support.cli.run_std runs it (same command, `.env` folder
    and environment), under the RSS wrapper; returns the result and the peak RSS in bytes."""
    cmd = [sys.executable, "-c", RSS_WRAPPER, "uv", "run", "--frozen", "--project", str(REPO)]
    cmd += ["std", "profile", "run", "--db", name]
    r = subprocess.run(
        cmd,
        cwd=env.parent,
        env=child_env(),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    m = MAXRSS.search(r.stderr or "")
    assert m, f"no MAXRSS_KB line from the wrapper:\n{out(r)}"
    return r, int(m.group(1)) * 1024


def _check_big(work_db: WorkDb, name: str, key: tuple[str, str, str], r: Any, rss: int) -> None:
    save_json(
        "t05_" + name + "_rss",
        {"max_rss_bytes": rss, "limit_bytes": RSS_LIMIT_BYTES, "exit": r.returncode},
    )
    assert r.returncode == 0, f"`std profile run --db {name}` exited {r.returncode}:\n{out(r)}"
    _, got = done_run(work_db, name)
    row = got.get(key)
    assert row is not None, f"no profile_column row for {key}"
    assert row["distinct_count"] == N_BIG, f"distinct_count {row['distinct_count']}, not {N_BIG}"
    assert rss < RSS_LIMIT_BYTES, f"peak RSS {rss} bytes, the limit is {RSS_LIMIT_BYTES}"


PG_BIG = (
    "INSERT INTO public.big (v) SELECT lpad(g::text, 10, '0') "
    "|| substr(repeat(md5(%s || g::text), 3), 1, 90) FROM generate_series(1, %s) AS g"
)
PG_BIG_CHECK = (
    "SELECT count(DISTINCT v), min(octet_length(v)), max(octet_length(v)) FROM public.big"
)


def test_P0_S16_T05_peak_rss_two_million_distinct_postgres(
    refdb: PgServer, work_db: WorkDb, src_pg: PgServer, rng: random.Random, tmp_path: Path
) -> None:
    salt = str(rng.randrange(2**32))
    with pg_database(src_pg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.big (v text)")
            conn.execute(PG_BIG, [salt, N_BIG])
            given = conn.execute(PG_BIG_CHECK).fetchone()
        assert given == (N_BIG, VALUE_BYTES, VALUE_BYTES), f"Given: (distinct, min, max) {given}"
        r, rss = _profile_rss(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        _check_big(work_db, PG_NAME, ("public", "big", "v"), r, rss)


CH_BIG = (
    "INSERT INTO {t} (v) SELECT concat(leftPad(toString(number), 10, '0'), "
    "substring(repeat(hex(MD5(concat({{salt:String}}, toString(number)))), 3), 1, 90)) "
    "FROM numbers({{n:UInt64}})"
)
CH_BIG_CHECK = "SELECT uniqExact(v), min(length(v)), max(length(v)) FROM {t}"


def test_P0_S16_T05_peak_rss_two_million_distinct_clickhouse(
    refdb: PgServer, work_db: WorkDb, src_ch: ChServer, rng: random.Random, tmp_path: Path
) -> None:
    salt = str(rng.randrange(2**32))
    with ch_database(src_ch) as db:
        table = f"{chq(db.database)}.{chq('big')}"
        admin = ch_client(db)
        try:
            admin.command(f"CREATE TABLE {table} (v String) ENGINE = MergeTree ORDER BY tuple()")
            admin.command(CH_BIG.format(t=table), parameters={"salt": salt, "n": N_BIG})
            given = tuple(admin.query(CH_BIG_CHECK.format(t=table)).result_rows[0])
        finally:
            admin.close()
        assert given == (N_BIG, VALUE_BYTES, VALUE_BYTES), f"Given: (distinct, min, max) {given}"
        r, rss = _profile_rss(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
        _check_big(work_db, CH_NAME, (db.database, "big", "v"), r, rss)
