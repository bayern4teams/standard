"""Shared helpers of the P1-S04 contract tests (20-phase-1.md P1-S04, write modes and column
actions; design.md D16, D19, #47, #128).

Every test drives the `std` CLI in a subprocess (03 §1.1) and reads the outcome in the `work.*`
tables of its own work database with its own SQL as `std_admin` (D1). Source tables are generated
per test from the run seed in a fresh database of the session's `src_pg` (PostgreSQL 16.15) or
`src_ch` (ClickHouse 26.8.2.7). No test needs reference names: all run on the plain `refdb`.

"The app user" of the plan is the `SRC_<NAME>_USER` of the `.env`. The tests create their own
login roles and users on the source servers, give them exactly the rights a case names, and point
the `.env` at them (`as_user`); profiling, suggesting and confirming the binding run before that,
as the source server's admin.

"Bound table" is read as the table of a binding. Every test confirms its bindings, so the result
is the same whether an implementation counts suggested bindings or only confirmed ones.

The owner-only commands run under a pseudo-terminal (`owner_run`): the helper types the
confirmation only when the command has printed exactly the text the test expects (02 §4).

Expected values come from the plan's text and from the test's own SQL (L2). Nothing here imports
`standard.*` (03 §2). Choices the plan leaves open are listed in evidence/P1-S04/progress.md.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import random
import re
import select
import string
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import clickhouse_connect
import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from psycopg import sql
from psycopg.rows import dict_row
from support import gen
from support.cli import REPO, child_env, run_std
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb, write_env

PG_NAME = SRC_PG_NAME.lower()  # `--db NAME`: the block name in lower case (02 §3.2)
CH_NAME = SRC_CH_NAME.lower()
ACTOR = "test-owner"
OWNER_TIMEOUT_S = 600
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")

# 02 §4: an owner-only command without a terminal.
OWNER_ONLY = "owner-only command: run it yourself in a terminal"
# 20-phase-1.md P1-S04, "Mode R guard"; {} is the database name.
MODE_R = "database {} is read-only (mode R); results stay in stdwork"
# 20-phase-1.md P1-S04, "Column actions".
NO_KEY = (
    "in-place correction needs a primary key or unique NOT NULL key (#128); ask the DBA to add one"
)
# 10-phase-0.md P0-S03 (`ident.std_column_names`, #37).
TOO_LONG = "column name too long for PostgreSQL (63-byte limit): ask the owner how to name it"

EVENTS_SQL = (
    "SELECT event_id, actor, actor_type, action, subject_kind, subject_id, reason, payload "
    "FROM work.decision_event WHERE action = %s ORDER BY event_id"
)
# What a session may show in pg_stat_activity and still count as "ran only SELECT": the SELECT
# itself, a server-side cursor over one, and transaction control (progress.md choice 5).
PG_READ_ONLY = re.compile(
    r"\s*(select|show|begin|start\s+transaction|set|commit|rollback|declare|fetch|close)\b",
    re.IGNORECASE,
)


def out(r: subprocess.CompletedProcess[str]) -> str:
    return ((r.stdout or "") + (r.stderr or ""))[-3000:]


def new_name() -> str:
    return f"p1s04_{uuid.uuid4().hex[:12]}"


def noise(r: random.Random, n: int) -> list[str]:
    """`n` distinct strings that are not names (random letters and a running number)."""
    return [
        "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(5, 9))) + f" {i:04d}"
        for i in range(n)
    ]


# --------------------------------------------------------------------------- PostgreSQL source


@contextlib.contextmanager
def pg_logins(src_pg: PgServer, count: int) -> Iterator[list[tuple[str, str]]]:
    """`count` fresh login roles (name, password) of the source server without any right. Open it
    before `pg_source`: the roles are dropped after the database that holds their rights."""
    made = [(new_name(), gen.secret()) for _ in range(count)]
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        for name, password in made:
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(name), sql.Literal(password)
                )
            )
    try:
        yield made
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            for name, _ in made:
                conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))


@contextlib.contextmanager
def pg_source(src_pg: PgServer, logins: list[tuple[str, str]] | None = None) -> Iterator[PgServer]:
    """A fresh database of the session's PostgreSQL source server; `logins` may connect to it."""
    name = new_name()
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
        for role, _ in logins or []:
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(ident, sql.Identifier(role))
            )
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def pg_run(db: PgServer, statements: list[str]) -> None:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        for statement in statements:
            conn.execute(statement)  # type: ignore[arg-type]  # the test's own literal DDL


def pg_insert(db: PgServer, table: str, columns: list[str], rows: list[tuple[Any, ...]]) -> None:
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(*table.split(".")),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() * len(columns)),
    )
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn, conn.cursor() as cur:
        cur.executemany(query, rows)


def pg_table_state(db: PgServer, table: str) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """The columns (name, type) and every row of `public.<table>`, to compare before and after."""
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        columns = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
            [table],
        ).fetchall()
        rows = conn.execute(
            sql.SQL("SELECT * FROM {} ORDER BY 1").format(sql.Identifier("public", table))
        ).fetchall()
    return columns, rows


@contextlib.contextmanager
def pg_sessions(db: PgServer, user: str) -> Iterator[set[tuple[int, str]]]:
    """Every (pid, query) that pg_stat_activity shows for `user` while the block runs, sampled
    every 10 ms over an admin connection. A session that ends leaves pg_stat_activity, so the view
    has to be read while the command runs; the caller proves with a session of its own that the
    sampling saw this user (progress.md choice 5)."""
    seen: set[tuple[int, str]] = set()
    stop = threading.Event()

    def watch() -> None:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            while True:  # at least one sample, also when the block ends before the first one
                seen.update(
                    (r[0], r[1])
                    for r in conn.execute(
                        "SELECT pid, query FROM pg_stat_activity WHERE usename = %s", [user]
                    ).fetchall()
                )
                if stop.wait(0.01):
                    break

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield seen
    finally:
        stop.set()
        thread.join(30)


# --------------------------------------------------------------------------- ClickHouse source


def chq(name: str) -> str:
    return "`" + name.replace("\\", "\\\\").replace("`", "``") + "`"


def ch_client(srv: ChServer) -> ChClient:
    return clickhouse_connect.get_client(
        host=srv.host,
        port=srv.port,
        username=srv.user,
        password=srv.password,
        database=srv.database,
    )


@contextlib.contextmanager
def ch_source(src_ch: ChServer) -> Iterator[ChServer]:
    name = new_name()
    client = ch_client(src_ch)
    try:
        client.command(f"CREATE DATABASE {chq(name)}")
        yield dataclasses.replace(src_ch, database=name)
    finally:
        client.command(f"DROP DATABASE IF EXISTS {chq(name)} SYNC")
        client.close()


@contextlib.contextmanager
def ch_logins(src_ch: ChServer, count: int) -> Iterator[list[tuple[str, str]]]:
    """`count` fresh ClickHouse users (name, password) without any grant."""
    made = [(new_name(), gen.secret()) for _ in range(count)]
    client = ch_client(src_ch)
    try:
        for name, password in made:  # the password is alphanumeric (gen.secret)
            client.command(
                f"CREATE USER {chq(name)} IDENTIFIED WITH sha256_password BY '{password}'"
            )
        yield made
    finally:
        for name, _ in made:
            client.command(f"DROP USER IF EXISTS {chq(name)}")
        client.close()


def ch_run(srv: ChServer, statements: list[str]) -> None:
    client = ch_client(srv)
    try:
        for statement in statements:
            client.command(statement)
    finally:
        client.close()


def ch_skills_table(db: ChServer, r: random.Random) -> None:
    """`<db>.t (id UInt64, skills String)` with 30 generated rows."""
    client = ch_client(db)
    try:
        client.command(
            f"CREATE TABLE {chq(db.database)}.t (id UInt64, skills String) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            "t", [[i, w] for i, w in enumerate(noise(r, 30), 1)],
            column_names=["id", "skills"], database=db.database,
        )  # fmt: skip
    finally:
        client.close()


# --------------------------------------------------------------------------- .env


def set_env(env: Path, **values: str) -> None:
    """Set or replace keys of a `.env` written by `write_env` (the mode 600 stays)."""
    lines = [ln for ln in env.read_text(encoding="utf-8").splitlines() if ln]
    keys = {ln.partition("=")[0] for ln in lines}
    lines = [
        f"{ln.partition('=')[0]}={values[ln.partition('=')[0]]}"
        if ln.partition("=")[0] in values
        else ln
        for ln in lines
    ]
    lines += [f"{k}={v}" for k, v in values.items() if k not in keys]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_env(
    folder: Path,
    refdb: PgServer,
    work: WorkDb,
    *,
    src_pg: PgServer | None = None,
    src_ch: ChServer | None = None,
) -> Path:
    """A `.env` for the test; the source user is the server's admin until `as_user`. The model
    vote of `std bindings suggest` is off (no `STD_LLM_URL`)."""
    env = write_env(folder / "env", refdb=refdb, work_db=work.name, src_pg=src_pg, src_ch=src_ch)
    set_env(env, STD_LLM_URL="", STD_LLM_MODEL="")
    return env


def as_user(env: Path, block: str, user: str, password: str) -> None:
    """Make `user` the app user of the source block `SRC_<block>_*`."""
    set_env(env, **{f"SRC_{block}_USER": user, f"SRC_{block}_PASSWORD": password})


# --------------------------------------------------------------------------- the CLI


def run_ok(env: Path, args: list[str]) -> str:
    r = run_std(args, env)
    assert r.returncode == 0, f"`std {' '.join(args)}` exited {r.returncode}:\n{out(r)}"
    return (r.stdout or "") + (r.stderr or "")


def owner_run(
    env: Path, args: list[str], expected: str, *, answer: str | None = None
) -> tuple[int, str]:
    """Run `std <args>` under a pseudo-terminal (02 §4: an owner-only command needs a terminal and
    a typed confirmation). The helper types `answer` (default: `expected`) once the command has
    printed `type exactly: <expected>`; a printed confirmation that differs from `expected` is
    never typed: the command is stopped. A command that stops before it prompts (it refused the
    input) just ends. Returns (exit code, everything it printed)."""
    import pty

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=env.parent,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    typed = False
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                if not typed:
                    shown = TYPE_EXACTLY.findall(buf.decode("utf-8", "replace"))
                    if expected in shown:
                        os.write(
                            master, ((answer if answer is not None else expected) + "\n").encode()
                        )
                        typed = True
                    elif shown:
                        proc.kill()  # another text than the test expects: never type it
                        break
            elif proc.poll() is not None:
                break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")


def owner_args(*args: str) -> list[str]:
    return [*args, "--actor", ACTOR, "--actor-type", "human"]


def confirm_binding(env: Path, work: WorkDb, table: str, column: str, fmt: str = "atomic") -> int:
    """Confirm the suggested binding of `table.column` as a `skill` column (P1-S03, built and
    locked); returns its binding ID."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT binding_id FROM work.source_binding WHERE table_name = %s AND column_name = %s",
            [table, column],
        ).fetchone()
    assert row is not None, f"`std bindings suggest` made no binding for {table}.{column}"
    binding_id: int = row[0]
    code, printed = owner_run(
        env,
        owner_args(
            "bindings", "confirm", "--binding", str(binding_id), "--type", "skill", "--format", fmt
        ),
        f"confirm binding {binding_id} skill {fmt}",
    )
    assert code == 0, f"`std bindings confirm` exited {code}:\n{printed[-2000:]}"
    return binding_id


def confirmed_binding(
    env: Path, work: WorkDb, name: str, table: str, column: str, fmt: str = "atomic"
) -> int:
    """Profile the source `name`, suggest its bindings, and confirm the one of `table.column`."""
    run_ok(env, ["profile", "run", "--db", name])
    run_ok(env, ["bindings", "suggest", "--db", name])
    return confirm_binding(env, work, table, column, fmt)


def writemode_confirm_args(name: str, mode: str) -> list[str]:
    return owner_args("writemode", "confirm", "--db", name, "--mode", mode)


def writemode_text(name: str, mode: str) -> str:
    """The confirmation of `std writemode confirm` (progress.md choice 2)."""
    return f"confirm writemode {name} {mode}"


def action_confirm_args(binding_id: int, *, in_place: bool) -> list[str]:
    flags = ["--add-id-columns", *(["--in-place"] if in_place else [])]
    return owner_args("actions", "confirm", "--binding", str(binding_id), *flags)


def action_text(binding_id: int, *, in_place: bool) -> str:
    """The confirmation of `std actions confirm` (progress.md choice 2)."""
    return f"confirm action {binding_id} add-id-columns" + (" in-place" if in_place else "")


# --------------------------------------------------------------------------- reading stdwork


def source_db(work: WorkDb, name: str) -> dict[str, Any]:
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT db_id, name, kind, write_mode_detected, write_mode, write_mode_event_id "
            "FROM work.source_db WHERE name = %s",
            [name],
        ).fetchone()
    assert row is not None, f"no work.source_db row named {name}"
    return row


def column_action(work: WorkDb, binding_id: int) -> dict[str, Any] | None:
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT add_id_columns, in_place_correction, id_column_name, status_column_name, "
            "status, event_id FROM work.column_action WHERE binding_id = %s",
            [binding_id],
        ).fetchone()


def events(work: WorkDb, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(EVENTS_SQL, [action]).fetchall()
