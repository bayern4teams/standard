"""Shared helpers of the P1-S03 contract tests (20-phase-1.md P1-S03, column-type detection and
confirmation; design.md D8, #27, #128).

Every test drives the `std` CLI in a subprocess (03 §1.1) and reads the outcome in the `work.*`
tables of its own work database with its own SQL as `std_admin` (D1). Source tables are generated
per test from the run seed (`STD_TEST_SEED`, 03 §1.3) in a fresh database of the session's `src_pg`
(PostgreSQL 16.15) or `src_ch` (ClickHouse 26.8.2.7). Tests that need real ESCO skill names (T01,
T02) run on the locked `refdb_loaded` fixture with the `skill` entities seeded; the others run on
the plain `refdb` fixture, whose stdref has no names.

The owner-only commands run under a pseudo-terminal (`owner_run`): the helper types the
confirmation only when the command has printed exactly the text the test expects (02 §4).

Expected values come from the plan's text and from the test's own SQL (L2). Nothing here imports
`standard.*` except `norm_value`, inside the function that needs it (03 §2).

Choices the plan leaves open are listed in evidence/P1-S03/progress.md; each is named where used.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import random
import re
import select
import string
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import clickhouse_connect
import psycopg
import pytest
from clickhouse_connect.driver.client import Client as ChClient
from psycopg import sql
from psycopg.rows import dict_row
from support.cli import REPO, child_env, run_std
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb, write_env

PG_NAME = SRC_PG_NAME.lower()  # `--db NAME`: the block name in lower case (02 §3.2)
CH_NAME = SRC_CH_NAME.lower()
PROMPT_FILE = REPO / "src" / "standard" / "bindings" / "prompts" / "column_type_v1.txt"
OWNER_TIMEOUT_S = 600
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")

BINDINGS_SQL = (
    "SELECT binding_id, schema_name, table_name, column_name, data_type, entity_type, "
    "value_format, delimiter, context, row_key, detection, status, event_id "
    "FROM work.source_binding"
)
EVENTS_SQL = (
    "SELECT event_id, actor, actor_type, action, subject_kind, subject_id, reason, evidence, "
    "payload FROM work.decision_event WHERE action = %s ORDER BY event_id"
)


def out(r: subprocess.CompletedProcess[str]) -> str:
    return ((r.stdout or "") + (r.stderr or ""))[-3000:]


# --------------------------------------------------------------------------- source databases


@contextlib.contextmanager
def pg_source(src_pg: PgServer) -> Iterator[PgServer]:
    """A fresh database of the session's PostgreSQL source server."""
    name = f"p1s03_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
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


def pg_scalar(db: PgServer, query: str, params: list[Any] | None = None) -> Any:
    with psycopg.connect(db.admin_url(db.database)) as conn:
        row = conn.execute(query, params).fetchone()  # type: ignore[call-overload]
    assert row is not None
    return row[0]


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
    name = f"p1s03_{uuid.uuid4().hex[:12]}"
    client = ch_client(src_ch)
    try:
        client.command(f"CREATE DATABASE {chq(name)}")
        yield dataclasses.replace(src_ch, database=name)
    finally:
        client.command(f"DROP DATABASE IF EXISTS {chq(name)} SYNC")
        client.close()


# --------------------------------------------------------------------------- work database, .env


@contextlib.contextmanager
def loaded_work_db(server: PgServer, folder: Path) -> Iterator[WorkDb]:
    """A fresh migrated stdwork_<rand> on any refdb server (the `work_db` fixture only knows the
    plain `refdb`; T01 and T02 need one on `refdb_loaded`)."""
    name = f"stdwork_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(server.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(server.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
        with psycopg.connect(server.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        env = write_env(folder / "work-env", refdb=server, work_db=name)
        r = run_std(["db", "migrate", "--target", "stdwork"], env)
        assert r.returncode == 0, f"stdwork migration failed:\n{out(r)}"
        yield WorkDb(name, server)
    finally:
        with psycopg.connect(server.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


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
    llm: tuple[str, str] | None = None,
) -> Path:
    """A `.env` for the test. The model vote is off (no `STD_LLM_URL`) unless `llm` gives the
    endpoint and model; the owner's own GPU keys are never used by accident."""
    env = write_env(folder / "env", refdb=refdb, work_db=work.name, src_pg=src_pg, src_ch=src_ch)
    set_env(env, STD_LLM_URL=llm[0] if llm else "", STD_LLM_MODEL=llm[1] if llm else "")
    return env


# --------------------------------------------------------------------------- ESCO skill names

_SEEDED: set[int] = set()

ESCO_SKILL_NAMES_SQL = (
    "SELECT name FROM (SELECT DISTINCT ON (n.norm_name) n.name, n.norm_name "
    "FROM ref.entity_name n JOIN ref.authority_release r ON r.release_id = n.source_release_id "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "WHERE a.code = 'esco' AND n.entity_type = 'skill' AND n.trusted AND n.valid_to IS NULL "
    "ORDER BY n.norm_name, n.name_id) q ORDER BY md5(norm_name || %s) LIMIT %s"
)
# The plan's reference match: the share of values whose norm_value is a current trusted name.
MATCH_SQL = (
    "SELECT count(*) FROM unnest(%s::text[]) AS v(norm) WHERE EXISTS "
    "(SELECT 1 FROM ref.entity_name n WHERE n.entity_type = %s AND n.norm_name = v.norm "
    "AND n.valid_to IS NULL AND n.trusted)"
)


def esco_skill_names(refdb_loaded: PgServer, folder: Path, seed: str, n: int) -> list[str]:
    """`n` real ESCO skill names (distinct after normalization) from stdref, chosen by the run
    seed. The `skill` entities are seeded once per session (`std refdata seed --type skill`,
    idempotent)."""
    if refdb_loaded.port not in _SEEDED:
        env = write_env(folder / "seed-env", refdb=refdb_loaded)
        r = run_std(["refdata", "seed", "--type", "skill"], env)
        assert r.returncode == 0, (
            f"`std refdata seed --type skill` exited {r.returncode}:\n{out(r)}"
        )
        _SEEDED.add(refdb_loaded.port)
    with psycopg.connect(refdb_loaded.app_url("stdref")) as conn:
        names = [r[0] for r in conn.execute(ESCO_SKILL_NAMES_SQL, [seed, n]).fetchall()]
    if len(names) < n:
        pytest.fail(
            f"release esco/unknown missing: stdref holds {len(names)} ESCO skill names, the test "
            f"needs {n}; load the active ESCO release (`std refdata load --source esco ...`)",
            pytrace=False,
        )
    return names


def own_match_rate(refdb: PgServer, entity_type: str, values: list[str]) -> float:
    """The test's own reference match rate: values whose norm_value is a trusted current name."""
    from standard.norm import norm_value

    norms = [norm_value(v) for v in values]
    with psycopg.connect(refdb.app_url("stdref")) as conn:
        row = conn.execute(MATCH_SQL, [norms, entity_type]).fetchone()
    assert row is not None
    return row[0] / len(norms)


def noise(r: random.Random, n: int) -> list[str]:
    """`n` distinct strings that are not names (random letters and a running number)."""
    return [
        "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(5, 9))) + f" {i:04d}"
        for i in range(n)
    ]


def entity_types(refdb: PgServer) -> list[str]:
    with psycopg.connect(refdb.app_url("stdref")) as conn:
        return [r[0] for r in conn.execute("SELECT code FROM ref.entity_type ORDER BY 1")]


# --------------------------------------------------------------------------- the CLI


def profile_and_suggest(env: Path, name: str) -> subprocess.CompletedProcess[str]:
    """`std profile run --db NAME`, then `std bindings suggest --db NAME`; returns the second."""
    p = run_std(["profile", "run", "--db", name], env)
    assert p.returncode == 0, f"`std profile run --db {name}` exited {p.returncode}:\n{out(p)}"
    return run_std(["bindings", "suggest", "--db", name], env)


def suggest_ok(env: Path, name: str) -> str:
    r = profile_and_suggest(env, name)
    assert r.returncode == 0, f"`std bindings suggest --db {name}` exited {r.returncode}:\n{out(r)}"
    return (r.stdout or "") + (r.stderr or "")


def bindings(work: WorkDb) -> dict[tuple[str, str], dict[str, Any]]:
    """(table, column) -> the row of work.source_binding (the tests use one schema)."""
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        rows = conn.execute(BINDINGS_SQL).fetchall()  # type: ignore[call-overload]
    return {(r["table_name"], r["column_name"]): r for r in rows}


def binding(work: WorkDb, table: str, column: str) -> dict[str, Any]:
    found = bindings(work)
    assert (table, column) in found, f"no binding for {table}.{column}; have {sorted(found)}"
    return found[(table, column)]


def events(work: WorkDb, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(EVENTS_SQL, [action]).fetchall()  # type: ignore[call-overload]


def set_status(work: WorkDb, binding_id: int, status: str) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute(
            "UPDATE work.source_binding SET status = %s WHERE binding_id = %s",
            [status, binding_id],
        )


# --------------------------------------------------------------------------- owner-only commands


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


def confirm_args(binding_id: int, entity_type: str, fmt: str, actor: str) -> list[str]:
    return [
        "bindings",
        "confirm",
        "--binding",
        str(binding_id),
        "--type",
        entity_type,
        "--format",
        fmt,
        "--actor",
        actor,
        "--actor-type",
        "human",
    ]


def confirm_text(binding_id: int, entity_type: str, fmt: str) -> str:
    """The confirmation of `std bindings confirm` (progress.md choice 3)."""
    return f"confirm binding {binding_id} {entity_type} {fmt}"


def context_json(path: Path, ctx: dict[str, Any]) -> Path:
    path.write_text(json.dumps(ctx), encoding="utf-8")
    return path
