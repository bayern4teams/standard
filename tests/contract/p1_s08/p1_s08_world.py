"""Shared helpers of the P1-S08 contract tests (20-phase-1.md P1-S08, DDL scripts and own DDL;
design.md D14, D15, D19, #37, #117, #119, #126).

Every test drives the `std` CLI in a subprocess (03 §1.1): `std writeback plan --binding ID`
prints the script, and writes it to `./writeback-plans/<db>/<binding>.sql` in the folder of the
`.env`. The test plays the DBA: it runs the script itself as the source server's admin, then
checks the result with its own SQL (D1). Source tables are generated per test in a fresh database
of the session's `src_pg` (PostgreSQL 16.15) or `src_ch` (ClickHouse 26.8.2.7); every test runs
on the plain `refdb` (no reference names).

Expected values come from the plan's text (the statements of the script) and from the test's own
data (L2). Nothing here imports `standard.*` (03 §2). The helpers of P1-S04 (owner-only commands
under a pseudo-terminal, `.env`, source servers) are reused through `tests/contract/p1_s08/
conftest.py`. Choices the plan leaves open are listed in evidence/P1-S08/progress.md.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import (
    ACTOR,
    CH_NAME,
    action_confirm_args,
    action_text,
    as_user,
    ch_client,
    ch_logins,
    chq,
    confirm_binding,
    make_env,
    out,
    owner_run,
    run_ok,
    writemode_confirm_args,
    writemode_text,
)
from support import gen
from support.cli import run_std
from support.containers import SRC_CH_NAME, ChServer, PgServer, WorkDb

# The passwords of the user `std_dict`: the plan's script holds the placeholder `<DBA sets>` for
# `CREATE USER` and `<set by DBA>` for the dictionary sources; the DBA (the test) replaces them.
DICT_PASSWORD = gen.secret()
DBA_PLACEHOLDERS = ("<DBA sets>", "<set by DBA>")
# An ALIAS column depends on its dictionary, a context dictionary on its source table: a test's
# own teardown drops them in one go.
NO_DEPENDENCY_CHECK = {"check_table_dependencies": 0}
CHUNK_ROWS = 10_000  # the plan's default chunk size (P1-S09), the autovacuum threshold of #119


# --------------------------------------------------------------------------- script text


def norm_sql(text: str) -> str:
    """The statements of a script: comment lines dropped, white space collapsed."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return " ".join(" ".join(lines).split())


def q(name: str) -> str:
    """A PostgreSQL identifier in double quotes, `"` doubled."""
    return '"' + name.replace('"', '""') + '"'


def pg_expected(
    schema: str,
    table: str,
    col: str,
    app: str,
    database: str,
    *,
    mode: str,
    in_place: bool = False,
    multi: bool = False,
) -> str:
    """The PostgreSQL statements of the plan for one binding (mode D: all; mode W: the ALTER),
    in the plan's order and spelling, white space collapsed."""
    t = f"{q(schema)}.{q(table)}"
    ids, status = (q(col + "_std_id"), q(col + "_std_status"))
    id_type, status_type = ("bigint[]", "text[]") if multi else ("bigint", "text")
    stmts = [
        f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {ids} {id_type}, "
        f"ADD COLUMN IF NOT EXISTS {status} {status_type};"
    ]
    if mode == "D":
        stmts += [
            f"GRANT SELECT ON {t} TO {q(app)};",
            f"GRANT UPDATE ({ids}, {status}) ON {t} TO {q(app)};",
        ]
        if in_place:
            stmts.append(f"GRANT UPDATE ({q(col)}) ON {t} TO {q(app)};")
        stmts += [
            f"GRANT TEMPORARY ON DATABASE {q(database)} TO {q(app)};",
            f"ALTER TABLE {t} SET (autovacuum_vacuum_scale_factor = 0, "
            f"autovacuum_vacuum_threshold = {CHUNK_ROWS});",
        ]
    return " ".join(stmts)


def split_ch(script: str) -> list[str]:
    """The statements of a ClickHouse script: split at `;` outside of `...`, '...' and "..."
    (escaped by a backslash or by doubling) and outside of `--` comments."""
    statements: list[str] = []
    cur: list[str] = []
    quote = ""
    i, n = 0, len(script)
    while i < n:
        c = script[i]
        if quote:
            cur.append(c)
            if c == "\\" and i + 1 < n:
                cur.append(script[i + 1])
                i += 1
            elif c == quote:
                if i + 1 < n and script[i + 1] == quote:
                    cur.append(quote)
                    i += 1
                else:
                    quote = ""
        elif c in "`'\"":
            quote = c
            cur.append(c)
        elif script.startswith("--", i):
            i = script.find("\n", i) if "\n" in script[i:] else n
            continue
        elif c == ";":
            if "".join(cur).strip():
                statements.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        statements.append("".join(cur).strip())
    return statements


# --------------------------------------------------------------------------- the CLI


def binding_id_of(work: WorkDb, table: str, column: str) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT binding_id FROM work.source_binding WHERE table_name = %s AND column_name = %s",
            [table, column],
        ).fetchone()
    assert row is not None, f"`std bindings suggest` made no binding for {table}.{column}"
    binding_id: int = row[0]
    return binding_id


def set_context(env: Path, binding_id: int, spec: dict[str, object]) -> None:
    """`std bindings set-context` (P1-S03, built and locked); the owner types the file's SHA-256."""
    file = env.parent / "context.json"
    file.write_text(json.dumps(spec), encoding="utf-8")
    args = [
        "bindings", "set-context", "--binding", str(binding_id), "--context-sql", str(file),
        "--actor", ACTOR, "--actor-type", "human",
    ]  # fmt: skip
    text = f"set context {binding_id} {hashlib.sha256(file.read_bytes()).hexdigest()}"
    code, printed = owner_run(env, args, text)
    assert code == 0, f"`std bindings set-context` exited {code}:\n{printed[-2000:]}"


def prepare(
    env: Path,
    work: WorkDb,
    name: str,
    table: str,
    column: str,
    mode: str,
    *,
    fmt: str = "atomic",
    in_place: bool = False,
    context: dict[str, object] | None = None,
) -> int:
    """Everything the owner does before a plan (P1-S03 and P1-S04, built and locked): profile and
    suggest as the source server's admin, the context, the confirmed binding as a `skill` column
    of format `fmt`, the confirmed write mode, the suggested and confirmed column action. Returns
    the binding ID."""
    run_ok(env, ["profile", "run", "--db", name])
    run_ok(env, ["bindings", "suggest", "--db", name])
    if context is not None:
        set_context(env, binding_id_of(work, table, column), context)
    binding_id = confirm_binding(env, work, table, column, fmt)
    code, printed = owner_run(env, writemode_confirm_args(name, mode), writemode_text(name, mode))
    assert code == 0, f"`std writemode confirm` exited {code}:\n{printed[-2000:]}"
    run_ok(env, ["actions", "suggest", "--binding", str(binding_id)])
    code, printed = owner_run(
        env,
        action_confirm_args(binding_id, in_place=in_place),
        action_text(binding_id, in_place=in_place),
    )
    assert code == 0, f"`std actions confirm` exited {code}:\n{printed[-2000:]}"
    return binding_id


def run_plan(env: Path, name: str, binding_id: int) -> tuple[str, str]:
    """`std writeback plan --binding ID`: returns (the script in the plan file, what it printed).
    The plan file is `./writeback-plans/<db>/<binding>.sql` and its statements are printed."""
    printed = run_ok(env, ["writeback", "plan", "--binding", str(binding_id)])
    file = env.parent / "writeback-plans" / name / f"{binding_id}.sql"
    assert file.is_file(), f"`std writeback plan` wrote no {file.relative_to(env.parent)}"
    script = file.read_text(encoding="utf-8")
    assert norm_sql(script), f"the plan file {file.relative_to(env.parent)} has no statement"
    assert norm_sql(script) in norm_sql(printed), (
        f"`std writeback plan` did not print the statements of its plan file:\n{printed[-2000:]}"
    )
    return script, printed


def run_apply(env: Path, binding_id: int) -> tuple[int, str]:
    r = run_std(["writeback", "apply", "--binding", str(binding_id)], env)
    return r.returncode, out(r)


# --------------------------------------------------------------------------- PostgreSQL


def pg_run_script(db: PgServer, script: str) -> None:
    """The DBA runs the whole script as the server's admin (one simple query, no parameters)."""
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        conn.execute(script)


def pg_columns(db: PgServer, schema: str, table: str) -> list[tuple[str, str]]:
    """(name, data type) of the columns of the table, in order."""
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        return [
            (r[0], r[1])
            for r in conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                [schema, table],
            ).fetchall()
        ]


def pg_scalar(db: PgServer, query: str, params: list[object] | None = None) -> object:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def pg_has_column_privilege(
    db: PgServer, user: str, schema: str, table: str, column: str, privilege: str
) -> bool:
    return bool(
        pg_scalar(
            db,
            "SELECT has_column_privilege(%s, format('%%I.%%I', %s::text, %s::text)::regclass, "
            "%s, %s)",
            [user, schema, table, column, privilege],
        )
    )


def pg_has_table_privilege(db: PgServer, user: str, schema: str, table: str, priv: str) -> bool:
    return bool(
        pg_scalar(
            db,
            "SELECT has_table_privilege(%s, format('%%I.%%I', %s::text, %s::text)::regclass, %s)",
            [user, schema, table, priv],
        )
    )


def pg_relfilenode(db: PgServer, schema: str, table: str) -> int:
    value = pg_scalar(
        db,
        "SELECT c.relfilenode::bigint FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relname = %s",
        [schema, table],
    )
    assert isinstance(value, int)
    return value


# --------------------------------------------------------------------------- ClickHouse


@contextlib.contextmanager
def ch_database(src_ch: ChServer, name: str) -> Iterator[ChServer]:
    """A fresh database of the session's ClickHouse source server, named `name`."""
    client = ch_client(src_ch)
    try:
        client.command(f"CREATE DATABASE {chq(name)}")
        yield dataclasses.replace(src_ch, database=name)
    finally:
        client.command(f"DROP DATABASE IF EXISTS {chq(name)} SYNC", settings=NO_DEPENDENCY_CHECK)
        client.close()


def drop_std(client: ChClient) -> None:
    client.command("DROP DATABASE IF EXISTS std SYNC", settings=NO_DEPENDENCY_CHECK)
    client.command("DROP USER IF EXISTS std_dict")


@contextlib.contextmanager
def std_database(src_ch: ChServer) -> Iterator[None]:
    """`std` and the user `std_dict` belong to the whole server, and binding IDs repeat from test
    to test (each has its own work database): every test starts and ends without both."""
    client = ch_client(src_ch)
    try:
        drop_std(client)
        yield
    finally:
        drop_std(client)
        client.close()


@dataclasses.dataclass
class ChCase:
    """A ClickHouse source with a planned binding. `admin` is the DBA's connection."""

    admin: ChClient
    database: str
    binding_id: int
    script: str
    app: str  # the app user: SELECT on the source database only, until the script runs

    def run_script(self) -> None:
        """The DBA fills in the passwords and runs the script, statement by statement."""
        script = self.script
        for placeholder in DBA_PLACEHOLDERS:
            script = script.replace(placeholder, DICT_PASSWORD)
        for statement in split_ch(script):
            self.admin.command(statement)

    def reload(self, *context_names: str) -> None:
        """Load the map and the chained context dictionaries (LIFETIME 0: no reload by itself)."""
        self.admin.command(f"SYSTEM RELOAD DICTIONARY std.dict_{self.binding_id}")
        for name in context_names:
            self.admin.command(f"SYSTEM RELOAD DICTIONARY std.ctx_{self.binding_id}_{name}")

    def fill_map(self, columns: list[str], rows: list[list[object]]) -> None:
        """Insert rows into `std.map_<binding>` (the app writes them in P1-S12; here the test)."""
        self.admin.insert(f"map_{self.binding_id}", rows, column_names=columns, database="std")

    def select(
        self, columns: str, table: str, tail: str = "", *, database: str = ""
    ) -> list[tuple[object, ...]]:
        """`SELECT <columns> FROM <database>.<table> <tail>` (the test's own names, quoted)."""
        parts = ["SELECT", columns, "FROM", chq(database or self.database) + "." + chq(table), tail]
        return [tuple(r) for r in self.admin.query(" ".join(parts)).result_rows]


@contextlib.contextmanager
def ch_case(
    refdb: PgServer,
    src_ch: ChServer,
    work_db: WorkDb,
    tmp_path: Path,
    *,
    database: str,
    build: Callable[[ChClient], None],
    table: str,
    column: str,
    fmt: str = "atomic",
    context: dict[str, object] | None = None,
) -> Iterator[ChCase]:
    """A ClickHouse database `database` that `build` fills, its confirmed binding of
    `table.column` in write mode D, the plan of it (run as the app user) and the DBA's connection.
    Nothing of the script has run when the block starts."""
    with (
        std_database(src_ch),
        ch_logins(src_ch, 1) as [(app, password)],
        ch_database(src_ch, database) as db,
    ):
        admin = ch_client(db)
        try:
            build(admin)
            admin.command(f"GRANT SELECT ON {chq(database)}.* TO {chq(app)}")
            env = make_env(tmp_path, refdb, work_db, src_ch=db)
            binding_id = prepare(
                env, work_db, CH_NAME, table, column, "D", fmt=fmt, context=context
            )
            as_user(env, SRC_CH_NAME, app, password)
            script, _ = run_plan(env, CH_NAME, binding_id)
            yield ChCase(admin, database, binding_id, script, app)
        finally:
            admin.close()


def ch_alias_columns(case: ChCase, table: str) -> dict[str, tuple[str, str]]:
    """name -> (type, default_kind) of the columns of `<database>.<table>` that have a default."""
    rows = case.admin.query(
        "SELECT name, type, default_kind FROM system.columns "
        "WHERE database = {db:String} AND table = {t:String} AND default_kind != ''",
        parameters={"db": case.database, "t": table},
    ).result_rows
    return {r[0]: (r[1], r[2]) for r in rows}
