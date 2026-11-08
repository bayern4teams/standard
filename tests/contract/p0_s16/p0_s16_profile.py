"""Shared helpers of the P0-S16 contract tests (10-phase-0.md P0-S16; design.md D2, D12; X0.2).

Every test drives `std profile run --db NAME` in a subprocess (03 §1.1) and reads the outcome in
`work.profile_run` / `work.profile_column` of its own `work_db` with its own SQL as `std_admin`
(D1). Source tables are generated per test from the run seed (`STD_TEST_SEED`, 03 §1.3) with known
distributions, in a fresh database of the session's `src_pg` (PostgreSQL 16.15) or `src_ch`
(ClickHouse 26.8.2.7) fixture, so the profile of one test never sees another test's tables. The
`.env` of a test is the locked `support.containers.write_env` pointed at that database (and, where
a test needs it, at a user the test created).

Expected counts come from the test's own SQL on the fixture tables (L2), and for the generated
main column that SQL is first checked against the numbers the generator itself put in.

Nothing here imports `standard.*`. Readings the plan leaves open are listed as questions in
evidence/P0-S16/progress.md; each is named where it is used.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import json
import random
import string
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import clickhouse_connect
import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from psycopg import sql
from support import gen
from support.cli import run_std
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb, write_env

# `--db NAME`: NAME is the block name of `.env` (`SRC_<NAME>_*`), which "becomes source_db.name in
# lower case" (02 §3.2). The tests pass the lower-case name (progress.md question 1).
PG_NAME = SRC_PG_NAME.lower()
CH_NAME = SRC_CH_NAME.lower()

# Blank values (norm.is_blank, 10-phase-0.md P0-S03: None, "" or only whitespace and the zero-width
# characters U+200B..U+200D, U+FEFF). The generators use only these characters for blanks, so the
# test's SQL can count blanks with one character class.
BLANK_CHARS = " \t\n  ​‌‍﻿"
BLANK_VALUES = ["", " ", "   ", "\t", "\n", "   ", " ", "​", "﻿", " ‌‍ "]
BLANK_RE = "^[" + BLANK_CHARS + "]*$"

DELIMITERS = (",", ";", "|")  # 10-phase-0.md P0-S16 step 3, delimiter_candidates

PROFILE_SQL = (
    "SELECT schema_name, table_name, column_name, data_type, row_count, row_count_exact, "
    "distinct_count, null_count, blank_count, json_array_share, delimiter_candidates, "
    "languages, suspect_invalid_share, length_p50, length_p95, length_max "
    "FROM work.profile_column WHERE run_id = %s"
)
LATEST_RUN_SQL = (
    "SELECT r.run_id, r.status, r.finished_at, r.error FROM work.profile_run r "
    "JOIN work.source_db s USING (db_id) WHERE s.name = %s ORDER BY r.run_id DESC LIMIT 1"
)
SOURCE_DB_SQL = "SELECT name, kind FROM work.source_db ORDER BY name"


# --------------------------------------------------------------------------- output and the CLI


def out(r: CompletedProcess[str]) -> str:
    text = (r.stdout or "") + (r.stderr or "")
    return text[-3000:]


def profile(env: Path, name: str) -> CompletedProcess[str]:
    return run_std(["profile", "run", "--db", name], env)


def profile_ok(env: Path, name: str) -> None:
    r = profile(env, name)
    assert r.returncode == 0, f"`std profile run --db {name}` exited {r.returncode}:\n{out(r)}"


def env_for(
    folder: Path,
    refdb: PgServer,
    work_db: WorkDb,
    *,
    pg: PgServer | None = None,
    ch: ChServer | None = None,
) -> Path:
    return write_env(folder, refdb=refdb, work_db=work_db.name, src_pg=pg, src_ch=ch)


# --------------------------------------------------------------------------- reading the profile


Key = tuple[str, str, str]  # (schema_name, table_name, column_name)


def latest_run(work_db: WorkDb, name: str) -> dict[str, Any]:
    from psycopg.rows import dict_row

    with psycopg.connect(work_db.admin_url(), row_factory=dict_row) as conn:
        row = conn.execute(LATEST_RUN_SQL, [name]).fetchone()
    assert row is not None, f"no work.profile_run row for source_db {name!r}"
    return dict(row)


def profile_rows(work_db: WorkDb, run_id: int) -> dict[Key, dict[str, Any]]:
    from psycopg.rows import dict_row

    with psycopg.connect(work_db.admin_url(), row_factory=dict_row) as conn:
        rows = conn.execute(PROFILE_SQL, [run_id]).fetchall()
    return {(r["schema_name"], r["table_name"], r["column_name"]): dict(r) for r in rows}


def done_run(work_db: WorkDb, name: str) -> tuple[dict[str, Any], dict[Key, dict[str, Any]]]:
    """The latest run of `name`, asserted finished without error, and its profile rows."""
    run = latest_run(work_db, name)
    assert run["status"] == "done", f"profile_run {run['run_id']}: status {run['status']!r}"
    assert run["finished_at"] is not None, f"profile_run {run['run_id']}: finished_at is NULL"
    assert run["error"] is None, f"profile_run {run['run_id']}: error {run['error']!r}"
    return run, profile_rows(work_db, run["run_id"])


def source_dbs(work_db: WorkDb) -> list[tuple[str, str]]:
    with psycopg.connect(work_db.admin_url()) as conn:
        return [(r[0], r[1]) for r in conn.execute(SOURCE_DB_SQL).fetchall()]


COUNT_FIELDS = ("row_count", "distinct_count", "null_count", "blank_count")


def count_problems(
    got: dict[Key, dict[str, Any]], expected: dict[Key, dict[str, int]]
) -> list[str]:
    """Differences between the profile rows and the test's own counts, for every expected column;
    also every profiled column that the test did not expect (a non-text column, D2)."""
    problems = [
        f"{k}: profiled, but not a text-like column" for k in sorted(set(got) - set(expected))
    ]
    for key, want in sorted(expected.items()):
        row = got.get(key)
        if row is None:
            problems.append(f"{key}: no profile_column row")
            continue
        for f in COUNT_FIELDS:
            if row[f] != want[f]:
                problems.append(f"{key}: {f} {row[f]!r}, the test's SQL gives {want[f]}")
        if row["row_count_exact"] is not True:
            problems.append(f"{key}: row_count_exact {row['row_count_exact']!r}, expected true")
    return problems


# --------------------------------------------------------------------------- fixture databases


def _pg_admin(srv: PgServer, db: str = "postgres") -> psycopg.Connection[Any]:
    return psycopg.connect(srv.admin_url(db), autocommit=True)


@contextlib.contextmanager
def pg_database(src_pg: PgServer) -> Iterator[PgServer]:
    """A fresh database on src_pg (PUBLIC has no rights on it), as a PgServer handle."""
    name = f"p0s16_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with _pg_admin(src_pg) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with _pg_admin(src_pg) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


Grant = Callable[[sql.Identifier], sql.Composable]


@contextlib.contextmanager
def pg_role(db: PgServer, grants: list[Grant]) -> Iterator[PgServer]:
    """A login role with CONNECT on `db` plus `grants` (each built for the role and run in `db`),
    as a PgServer handle whose admin user is that role."""
    name = f"p0s16_u_{uuid.uuid4().hex[:10]}"
    pw = gen.secret()
    role = sql.Identifier(name)
    with _pg_admin(db, db.database) as conn:
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(role, sql.Literal(pw)))
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db.database), role)
        )
        for grant in grants:
            conn.execute(grant(role))
    try:
        yield dataclasses.replace(db, admin_user=name, admin_password=pw)
    finally:
        with _pg_admin(db, db.database) as conn:
            conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
            conn.execute(sql.SQL("DROP ROLE {}").format(role))


def ch_client(srv: ChServer, *, user: str | None = None, password: str | None = None) -> ChClient:
    return clickhouse_connect.get_client(
        host=srv.host,
        port=srv.port,
        username=user or srv.user,
        password=srv.password if password is None else password,
        database=srv.database,
    )


def chq(name: str) -> str:
    """A ClickHouse identifier in backticks, with backslashes and backticks doubled (#178)."""
    return "`" + name.replace("\\", "\\\\").replace("`", "``") + "`"


@contextlib.contextmanager
def ch_database(src_ch: ChServer) -> Iterator[ChServer]:
    """A fresh database on src_ch, as a ChServer handle."""
    name = f"p0s16_{uuid.uuid4().hex[:12]}"
    client = ch_client(src_ch)
    try:
        client.command(f"CREATE DATABASE {chq(name)}")
        yield dataclasses.replace(src_ch, database=name)
    finally:
        client.command(f"DROP DATABASE IF EXISTS {chq(name)} SYNC")
        client.close()


@contextlib.contextmanager
def ch_user(db: ChServer, grants: list[str]) -> Iterator[ChServer]:
    """A ClickHouse user with `grants` (each `GRANT ... TO {user}`), as a ChServer handle."""
    name = f"p0s16_u_{uuid.uuid4().hex[:10]}"
    pw = gen.secret()  # alphanumeric, so it is safe inside the quotes
    client = ch_client(db)
    try:
        client.command(f"CREATE USER {chq(name)} IDENTIFIED WITH sha256_password BY '{pw}'")
        for g in grants:
            client.command(g.format(user=chq(name), db=chq(db.database)))
        yield dataclasses.replace(db, user=name, password=pw)
    finally:
        client.command(f"DROP USER IF EXISTS {chq(name)}")
        client.close()


# --------------------------------------------------------------------------- generated values


def _ascii(r: random.Random, n: int) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(n))


def _day(r: random.Random) -> dt.date:
    return dt.date(2020, 1, 1) + dt.timedelta(days=r.randint(0, 999))


def long_description(r: random.Random, i: int) -> str:
    """Over 120 characters and over 12 tokens (the suspect rule of step 3)."""
    return " ".join(gen.rand_name(r) for _ in range(r.randint(20, 40))) + f" {i}"


def main_values(r: random.Random) -> tuple[list[str | None], dict[str, int]]:
    """The main column: N distinct values (names, J JSON arrays, delimited lists, long
    descriptions, hostile values), each repeated 1-4 times, plus K blank and M null rows, shuffled.
    Returns the values and the generator's own counts (rows, distinct, nulls, blanks)."""
    distinct = [f"{gen.rand_name(r)} {i}" for i in range(r.randint(200, 400))]
    distinct += [
        json.dumps([gen.rand_name(r), i, r.random() < 0.5], ensure_ascii=False)
        for i in range(r.randint(10, 40))
    ]
    distinct += [
        r.choice(DELIMITERS).join(gen.rand_name(r) for _ in range(r.randint(2, 4))) + f" {i}"
        for i in range(r.randint(10, 40))
    ]
    distinct += [long_description(r, i) for i in range(r.randint(5, 20))]
    distinct += [
        gen.hostile_value(r, k) for k in ("quotes", "control", "script", "sql", "long", "rtl")
    ]
    distinct = list(dict.fromkeys(distinct))
    values: list[str | None] = []
    for v in distinct:
        values += [v] * r.randint(1, 4)
    k = r.randint(20, 60)
    m = r.randint(20, 60)
    blanks = [r.choice(BLANK_VALUES) for _ in range(k)]
    values += blanks
    values += [None] * m
    r.shuffle(values)
    counts = {
        "row_count": len(values),
        "distinct_count": len(set(distinct) | set(blanks)),
        "null_count": m,
        "blank_count": k,
    }
    return values, counts


def pick(
    r: random.Random, pool: list[Any], n: int, *, nulls: float = 0.0, blanks: float = 0.0
) -> list[Any]:
    """n values drawn from pool, with a share of NULLs and of blank values."""
    out: list[Any] = []
    for _ in range(n):
        x = r.random()
        if x < nulls:
            out.append(None)
        elif x < nulls + blanks:
            out.append(r.choice(BLANK_VALUES))
        else:
            out.append(r.choice(pool))
    return out


def names(r: random.Random, n: int, max_len: int = 200) -> list[str]:
    return list(dict.fromkeys(f"{gen.rand_name(r)} {i}"[-max_len:] for i in range(n)))


# --------------------------------------------------------------------------- PostgreSQL tables


@dataclasses.dataclass
class PgCol:
    name: str
    type: str  # SQL type text (a literal of the test, never a generated name)
    values: list[Any]
    text_like: bool  # 10-phase-0.md P0-S16 step 2: profiled or not


def pg_create(
    db: PgServer, schema: str, table: str, cols: list[PgCol], *, create_schema: bool = False
) -> None:
    """CREATE TABLE schema.table and insert the column values row by row."""
    n = {len(c.values) for c in cols}
    assert len(n) == 1, "all columns need the same number of rows"
    s, t = sql.Identifier(schema), sql.Identifier(table)
    defs = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(c.name), sql.SQL(c.type)) for c in cols
    )
    names_ = sql.SQL(", ").join(sql.Identifier(c.name) for c in cols)
    marks = sql.SQL(", ").join(sql.Placeholder() for _ in cols)
    with _pg_admin(db, db.database) as conn:
        if create_schema:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(s))
        conn.execute(sql.SQL("CREATE TABLE {}.{} ({})").format(s, t, defs))
        with conn.cursor() as cur:
            cur.executemany(
                sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(s, t, names_, marks),
                list(zip(*(c.values for c in cols), strict=True)),
            )


PG_COUNTS = (
    "SELECT count(*), count(DISTINCT {c}::text), count(*) FILTER (WHERE {c} IS NULL), "
    "count(*) FILTER (WHERE {c} IS NOT NULL AND {c}::text ~ %s) FROM {s}.{t}"
)


def pg_counts(db: PgServer, schema: str, table: str, column: str) -> dict[str, int]:
    """The test's own counts of one column (03 §1.2): rows, distinct non-NULL values, NULL rows,
    and non-NULL rows whose text is blank (progress.md question 2)."""
    q = sql.SQL(PG_COUNTS).format(
        c=sql.Identifier(column), s=sql.Identifier(schema), t=sql.Identifier(table)
    )
    with _pg_admin(db, db.database) as conn:
        row = conn.execute(q, [BLANK_RE]).fetchone()
    assert row is not None
    return dict(zip(COUNT_FIELDS, (int(x) for x in row), strict=True))


def pg_expected(
    db: PgServer, tables: dict[tuple[str, str], list[PgCol]]
) -> dict[Key, dict[str, int]]:
    return {
        (s, t, c.name): pg_counts(db, s, t, c.name)
        for (s, t), cols in tables.items()
        for c in cols
        if c.text_like
    }


def pg_main_columns(r: random.Random) -> tuple[list[PgCol], dict[str, int]]:
    """Every text-like type of step 2 (text, varchar, char, json, jsonb, arrays of text and
    varchar) and three that must not be profiled (integer, date, integer[])."""
    val, counts = main_values(r)
    n = len(val)
    pool = names(r, max(10, n // 3))
    short = [p[:40] for p in pool]
    fixed = list(dict.fromkeys(_ascii(r, 12) for _ in range(max(10, n // 4))))
    docs = [json.dumps({"k": i, "n": p}, ensure_ascii=False) for i, p in enumerate(pool)]
    docs += [json.dumps([i, p], ensure_ascii=False) for i, p in enumerate(pool[: len(pool) // 2])]
    arrays = [[r.choice(pool) for _ in range(r.randint(1, 3))] for _ in range(max(10, n // 4))]
    short_arrays = [[r.choice(short) for _ in range(r.randint(1, 3))] for _ in range(n // 4 + 10)]
    cols = [
        PgCol("val", "text", val, True),
        PgCol("vc", "varchar(300)", pick(r, pool, n, nulls=0.05, blanks=0.05), True),
        PgCol("chr", "char(12)", pick(r, fixed + [""], n, nulls=0.05), True),
        PgCol("js", "json", pick(r, docs, n, nulls=0.05), True),
        PgCol("jb", "jsonb", pick(r, docs, n, nulls=0.05), True),
        PgCol("arr", "text[]", pick(r, arrays, n, nulls=0.05), True),
        PgCol("vca", "varchar(40)[]", pick(r, short_arrays, n, nulls=0.05), True),
        PgCol("num", "integer", pick(r, list(range(1000)), n, nulls=0.05), False),
        PgCol("day", "date", [_day(r) for _ in range(n)], False),
        PgCol("nums", "integer[]", pick(r, [[1, 2], [3], [4, 5, 6]], n, nulls=0.05), False),
    ]
    return cols, counts


def pg_simple_columns(r: random.Random, n: int) -> list[PgCol]:
    pool = names(r, max(5, n // 2))
    return [
        PgCol("a", "text", pick(r, pool, n, nulls=0.1, blanks=0.1), True),
        PgCol("b", "varchar(250)", pick(r, pool, n, nulls=0.1), True),
        PgCol("c", "bigint", pick(r, list(range(50)), n), False),
    ]


# --------------------------------------------------------------------------- ClickHouse tables


@dataclasses.dataclass
class ChCol:
    name: str
    type: str
    values: list[Any]
    text_like: bool


def ch_create(client: ChClient, db: str, table: str, cols: list[ChCol]) -> None:
    """CREATE TABLE db.table (MergeTree, so system.parts counts its rows) and insert the rows."""
    defs = ", ".join(f"{chq(c.name)} {c.type}" for c in cols)
    full = f"{chq(db)}.{chq(table)}"
    client.command(f"CREATE TABLE {full} ({defs}) ENGINE = MergeTree ORDER BY tuple()")
    rows = [list(row) for row in zip(*(c.values for c in cols), strict=True)]
    if all(c.name.isidentifier() for c in cols) and table.isidentifier():
        client.insert(table, rows, column_names=[c.name for c in cols], database=db)
        return
    # Hostile names: one INSERT per row, values bound as parameters, names quoted by chq.
    names_ = ", ".join(chq(c.name) for c in cols)
    marks = ", ".join(f"{{p{i}:{c.type}}}" for i, c in enumerate(cols))
    for row in rows:
        client.command(
            f"INSERT INTO {full} ({names_}) SELECT {marks}",
            parameters={f"p{i}": v for i, v in enumerate(row)},
        )


CH_COUNTS = (
    "SELECT count(), uniqExact({c}), countIf(isNull({c})), "
    "countIf(isNotNull({c}) AND match(toString({c}), {{p:String}})) FROM {t}"
)


def ch_counts(client: ChClient, db: str, table: str, column: str) -> dict[str, int]:
    """The test's own counts of one column: rows, distinct non-NULL values (uniqExact), NULL rows,
    non-NULL rows whose text is blank."""
    q = CH_COUNTS.format(c=chq(column), t=f"{chq(db)}.{chq(table)}")
    row = client.query(q, parameters={"p": BLANK_RE}).result_rows[0]
    return dict(zip(COUNT_FIELDS, (int(x) for x in row), strict=True))


def ch_expected(
    client: ChClient, db: str, tables: dict[str, list[ChCol]]
) -> dict[Key, dict[str, int]]:
    """Expected counts per text-like column; the schema of a ClickHouse column is its database
    (progress.md question 3)."""
    return {
        (db, t, c.name): ch_counts(client, db, t, c.name)
        for t, cols in tables.items()
        for c in cols
        if c.text_like
    }


def ch_main_columns(r: random.Random) -> tuple[list[ChCol], dict[str, int]]:
    """Every text-like type of step 2 (String, FixedString, LowCardinality(String), Nullable of
    these, Array(String)) and four that must not be profiled (Int32, Nullable(Int32), Date,
    Array(Int32))."""
    val, counts = main_values(r)
    n = len(val)
    pool = names(r, max(10, n // 3))
    fixed = list(dict.fromkeys(_ascii(r, 8) for _ in range(max(10, n // 4))))
    small = pool[:10]
    arrays = [[r.choice(pool) for _ in range(r.randint(1, 3))] for _ in range(max(10, n // 4))]
    days = [_day(r) for _ in range(n)]
    cols = [
        ChCol("val", "Nullable(String)", val, True),
        ChCol("s", "String", pick(r, pool, n, blanks=0.05), True),
        ChCol("fs", "FixedString(8)", pick(r, fixed, n), True),
        ChCol("nfs", "Nullable(FixedString(8))", pick(r, fixed, n, nulls=0.05), True),
        ChCol("lc", "LowCardinality(String)", pick(r, small, n, blanks=0.05), True),
        ChCol("arr", "Array(String)", pick(r, arrays, n), True),
        ChCol("num", "Int32", pick(r, list(range(1000)), n), False),
        ChCol("nnum", "Nullable(Int32)", pick(r, list(range(1000)), n, nulls=0.05), False),
        ChCol("day", "Date", days, False),
        ChCol("nums", "Array(Int32)", pick(r, [[1, 2], [3], [4, 5, 6]], n), False),
    ]
    return cols, counts


def ch_simple_columns(r: random.Random, n: int) -> list[ChCol]:
    pool = names(r, max(5, n // 2))
    return [
        ChCol("a", "Nullable(String)", pick(r, pool, n, nulls=0.1, blanks=0.1), True),
        ChCol("b", "String", pick(r, pool, n, blanks=0.1), True),
        ChCol("c", "Int64", pick(r, list(range(50)), n), False),
    ]


# --------------------------------------------------------------------------- waiting


def wait_until(check: Any, what: str, timeout: float = 60.0) -> Any:
    """Poll `check()` until it returns a truthy value; fail naming `what` after `timeout` s."""
    deadline = time.monotonic() + timeout
    while True:
        value = check()
        if value:
            return value
        assert time.monotonic() < deadline, f"timed out after {timeout:.0f} s waiting for {what}"
        time.sleep(0.5)
