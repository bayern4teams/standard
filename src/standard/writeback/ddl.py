"""DDL scripts for mode D and own DDL for mode W (20-phase-1.md P1-S08; design.md D14, D15, D19,
#37, #117, #119, #126).

`plan` builds the exact statements for the write mode of a confirmed binding: the DBA runs them in
mode D, the app runs them in mode W (`apply`). `apply` first checks that the ID and status columns
exist (the check "action confirmed and columns exist" of P1-S09 step 1); the mapping write itself
is `pg.py` (P1-S09). The script never holds a password: `<DBA sets>` and `<set by DBA>` stay
placeholders.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from standard.bindings.actions import NO_KEY, ch_connect, in_place_reason, require_write_mode
from standard.bindings.confirm import BindingError, get_binding, require_confirmed
from standard.config import ENV_FILE, Settings, SourceDbSettings
from standard.db.ident import ch_ident, ch_str, pg_ident
from standard.writeback import pg

PLAN_DIR = "writeback-plans"
CHUNK_ROWS = 10_000  # the default chunk of `apply` (P1-S09), the autovacuum threshold of #119
DICT_USER = "std_dict"
DICT_PLACEHOLDER = "<set by DBA>"  # the password of a dictionary source, never in the script
USER_PLACEHOLDER = "<DBA sets>"
NAME = re.compile(r"\w+")
SAME_ROW = re.compile(r"(?<![\w`\"])s\.")  # the alias `s` of the source row in a context expression
JOINED = re.compile(r"(?<![\w`\"])j\.")  # the alias `j` of the context join
LAMBDA = "std_x"  # the element in `arrayMap`, kept clear of source column names
PG_ACTION_SQL = (
    "SELECT d.write_mode, a.status, a.in_place_correction, a.id_column_name, a.status_column_name "
    "FROM work.source_binding b JOIN work.source_db d USING (db_id) "
    "LEFT JOIN work.column_action a ON a.binding_id = b.binding_id WHERE b.binding_id = %s"
)
PG_MISSING_SQL = (
    "SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(%s) AND attname = ANY(%s) "
    "AND NOT attisdropped"
)
CH_MISSING_SQL = (
    "SELECT name FROM system.columns WHERE database = {d:String} AND table = {t:String} "
    "AND name IN {n:Array(String)}"
)
CH_KEY_TYPE_SQL = (
    "SELECT type FROM system.columns WHERE database = {d:String} AND table = {t:String} "
    "AND name = {n:String}"
)


class PlanError(Exception):
    """A plan or apply that cannot go on. The message says how to fix it (J11)."""


@dataclass
class Case:
    """Everything a plan needs: the binding, its write mode and column action, the input DB."""

    row: dict[str, Any]
    mode: str
    in_place: bool
    id_column: str
    status_column: str
    src: SourceDbSettings

    @property
    def multi(self) -> bool:
        return bool(self.row["value_format"] != "atomic")


def load(settings: Settings, binding_id: int) -> Case:
    """The binding, after the checks of D8 (confirmed), D19 (write mode D or W) and #37 (the
    column action is confirmed)."""
    require_confirmed(settings, binding_id)
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = get_binding(work, binding_id)
    require_write_mode(settings, row["db_name"], {"D", "W"})
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        mode, status, in_place, id_column, status_column = work.execute(
            PG_ACTION_SQL, [binding_id]
        ).fetchone()  # type: ignore[misc]
    if status != "confirmed":
        raise BindingError(
            f"binding {binding_id} has no confirmed column action. Fix: the owner runs "
            f"`std actions suggest --binding {binding_id}` and `std actions confirm --binding "
            f"{binding_id} --add-id-columns` in a terminal"
        )
    src = settings.sources.get(row["db_name"])
    if src is None:
        raise BindingError(
            f"no input database '{row['db_name']}'. Fix: add the SRC_{row['db_name'].upper()}_* "
            "block to .env"
        )
    return Case(row, mode, bool(in_place), id_column, status_column, src)


# --------------------------------------------------------------------------- PostgreSQL


def pg_statements(case: Case) -> list[sql.Composed]:
    """Mode D: all statements. Mode W: the ALTER and the autovacuum setting (the app's own, no
    GRANT). Multi-value: `bigint[]` / `text[]`."""
    row = case.row
    t = pg_ident(row["schema_name"], row["table_name"])
    ids, status = (pg_ident(case.id_column), pg_ident(case.status_column))
    id_type, status_type = ("bigint[]", "text[]") if case.multi else ("bigint", "text")
    alter = sql.SQL(
        "ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {i} {it}, ADD COLUMN IF NOT EXISTS {s} {st}"
    ).format(t=t, i=ids, it=sql.SQL(id_type), s=status, st=sql.SQL(status_type))
    autovacuum = sql.SQL(
        "ALTER TABLE {t} SET (autovacuum_vacuum_scale_factor = 0, "
        "autovacuum_vacuum_threshold = {n})"
    ).format(t=t, n=sql.Literal(CHUNK_ROWS))
    if case.mode != "D":
        return [alter, autovacuum]
    app = pg_ident(case.src.user)
    grants = [
        sql.SQL("GRANT SELECT ON {t} TO {a}").format(t=t, a=app),
        sql.SQL("GRANT UPDATE ({i}, {s}) ON {t} TO {a}").format(i=ids, s=status, t=t, a=app),
    ]
    if case.in_place:
        grants.append(
            sql.SQL("GRANT UPDATE ({c}) ON {t} TO {a}").format(
                c=pg_ident(row["column_name"]), t=t, a=app
            )
        )
    grants.append(
        sql.SQL("GRANT TEMPORARY ON DATABASE {d} TO {a}").format(
            d=pg_ident(case.src.database), a=app
        )
    )
    return [alter, *grants, autovacuum]


# --------------------------------------------------------------------------- ClickHouse


def ch_context(case: Case, client: Any) -> tuple[list[str], list[str], list[str], list[str]]:
    """(context keys, key expressions of the tuple, `std.ctx_*` dictionary statements, the context
    tables to grant). A key with a chained dictionary (#126) reads it by the source key; any other
    key is an expression over the row (`s.` removed: an ALIAS has no alias of the row). A key that
    needs the join and has no chained dictionary was dropped by `set-context` (a context table
    with duplicate keys): it is left out, so the map is keyed without it and its values show
    `ambiguous` (P1-S12).
    ponytail: the removal is textual, so a column of another table named `s` in a subquery is not
    told apart."""
    b = case.row["binding_id"]
    context = case.row["context"] or {}
    dicts = {d["name"]: d for d in context.get("ch_context_dicts", [])}
    for name in dicts:
        if not NAME.fullmatch(name):
            raise PlanError(f"context dictionary name {name!r} must be letters, digits, _")
    keys: list[str] = []
    exprs: list[str] = []
    for key, expr in (context.get("columns") or {}).items():
        if key in dicts:
            d = dicts[key]
            exprs.append(
                f"dictGetOrDefault({ch_str(f'std.ctx_{b}_{key}')}, {ch_str(d['attr'])}, "
                f"{ch_ident(d['source_key'])}, '')"
            )
        elif JOINED.search(expr):
            continue  # a dropped ALIAS context (#126): no map column, no tuple element
        else:
            exprs.append(f"ifNull(toString({SAME_ROW.sub('', expr)}), '')")
        keys.append(key)
    statements: list[str] = []
    tables: list[str] = []
    for key, d in dicts.items():
        database, _, table = d["table"].partition(".")
        found = client.query(
            CH_KEY_TYPE_SQL, parameters={"d": database, "t": table, "n": d["key"]}
        ).result_rows
        if not found:
            raise PlanError(
                f"context table {d['table']} has no column {d['key']!r}. Fix: correct the "
                "context with `std bindings set-context`"
            )
        # ponytail: a HASHED dictionary needs an unsigned integer key; others fail at CREATE.
        key_type = re.sub(r"^(Nullable|LowCardinality)\((.*)\)$", r"\2", found[0][0])
        statements.append(
            f"CREATE DICTIONARY IF NOT EXISTS std.{ch_ident(f'ctx_{b}_{key}')} "
            f"({ch_ident(d['key'])} {key_type}, {ch_ident(d['attr'])} String DEFAULT '') "
            f"PRIMARY KEY {ch_ident(d['key'])} SOURCE(CLICKHOUSE(DB {ch_str(database)} "
            f"TABLE {ch_str(table)} USER {ch_str(DICT_USER)} PASSWORD {ch_str(DICT_PLACEHOLDER)})) "
            "LAYOUT(HASHED()) LIFETIME(MIN 3600 MAX 7200)"
        )
        tables.append(f"{ch_ident(database)}.{ch_ident(table)}")
    return keys, exprs, statements, tables


def alias_expression(case: Case, attr: str, exprs: list[str], native: bool) -> str:
    """The ALIAS expression of the ID (`attr` entity_id) or status (`attr` status) column."""
    col = ch_ident(case.row["column_name"])
    b = case.row["binding_id"]
    ids = attr == "entity_id"
    default, array_default = (
        ("toUInt64(0)", "CAST([], 'Array(UInt64)')")
        if ids
        else (
            "''",
            "CAST([], 'Array(String)')",
        )
    )

    def get(plural: str, cell: str, fallback: str) -> str:
        key = ", ".join([f"ifNull(toString({cell}), '')", *exprs])
        return f"dictGetOrDefault('std.dict_{b}', '{plural}', tuple({key}), {fallback})"

    if native:  # native Array(String) column: one lookup per element (D15: 0 / status for none)
        return f"arrayMap({LAMBDA} -> {get(attr, LAMBDA, default)}, {col})"
    if case.multi:  # JSON array or delimited cell: keyed by the raw cell
        return get("entity_ids" if ids else "statuses", col, array_default)
    value = get(attr, col, default)
    inner = f"nullIf({value}, {'0' if ids else repr('')})"
    return f"if({col} IS NULL, NULL, {inner})"


def map_table_statement(b: int, keys: list[str], suffix: str = "") -> str:
    """`CREATE TABLE` of the map `std.map_<b><suffix>`: one statement for the plan and for the
    helper table `map_<b>_new` of `apply` (P1-S12), so the two cannot differ."""
    ctx_cols = "".join(f", {ch_ident(k)} String" for k in keys)
    order = ", ".join(["raw_value", *(ch_ident(k) for k in keys)])
    return (
        f"CREATE TABLE IF NOT EXISTS std.{ch_ident(f'map_{b}{suffix}')} "
        f"(raw_value String{ctx_cols}, "
        "entity_id UInt64, status LowCardinality(String), entity_ids Array(UInt64), "
        f"statuses Array(String)) ENGINE = MergeTree ORDER BY ({order})"
    )


def ch_statements(case: Case, client: Any) -> list[str]:
    """Mode D: all statements of the plan. Mode W: without `CREATE USER` and the grants.
    ponytail: no `DEFAULT` on the array attributes (26.8 does not parse it) and the reload grant is
    global (`ON *.*`, 26.8 refuses it on a database). `SELECT ON system.dictionaries` and
    `SHOW DICTIONARIES ON std.*` (system.dictionaries filters rows by it) let apply
    check the reload (P1-S12 choice, listed in the report)."""
    row = case.row
    b = row["binding_id"]
    keys, exprs, dict_statements, tables = ch_context(case, client)
    ctx_cols = "".join(f", {ch_ident(k)} String" for k in keys)
    order = ", ".join(["raw_value", *(ch_ident(k) for k in keys)])
    statements = [
        "CREATE DATABASE IF NOT EXISTS std",
        map_table_statement(b, keys),
        f"CREATE DICTIONARY IF NOT EXISTS std.dict_{b} (raw_value String{ctx_cols}, "
        "entity_id UInt64 DEFAULT 0, status String DEFAULT '', entity_ids Array(UInt64), "
        f"statuses Array(String)) PRIMARY KEY {order} "
        f"SOURCE(CLICKHOUSE(DB 'std' TABLE 'map_{b}' USER {ch_str(DICT_USER)} "
        f"PASSWORD {ch_str(DICT_PLACEHOLDER)})) LAYOUT(COMPLEX_KEY_HASHED()) LIFETIME(0)",
        *dict_statements,
    ]
    native = row["value_format"] == "native_array"
    if case.multi:
        id_type, status_type = "Array(UInt64)", "Array(String)"
    else:
        id_type, status_type = "Nullable(UInt64)", "Nullable(String)"
    statements.append(
        f"ALTER TABLE {ch_ident(row['schema_name'])}.{ch_ident(row['table_name'])} "
        f"ADD COLUMN IF NOT EXISTS {ch_ident(case.id_column)} {id_type} ALIAS "
        f"{alias_expression(case, 'entity_id', exprs, native)}, "
        f"ADD COLUMN IF NOT EXISTS {ch_ident(case.status_column)} {status_type} ALIAS "
        f"{alias_expression(case, 'status', exprs, native)}"
    )
    if case.mode == "D":
        app = ch_ident(case.src.user)
        statements += [
            f"CREATE USER IF NOT EXISTS {ch_ident(DICT_USER)} IDENTIFIED BY "
            f"{ch_str(USER_PLACEHOLDER)} HOST LOCAL",
            f"GRANT SELECT ON std.* TO {ch_ident(DICT_USER)}",
            *(f"GRANT SELECT ON {t} TO {ch_ident(DICT_USER)}" for t in tables),
            f"GRANT SELECT, INSERT, CREATE TABLE, DROP TABLE ON std.* TO {app}",
            f"GRANT SYSTEM RELOAD DICTIONARY ON *.* TO {app}",
            f"GRANT SELECT ON system.dictionaries TO {app}",
            f"GRANT SHOW DICTIONARIES ON std.* TO {app}",
        ]
    return statements


# --------------------------------------------------------------------------- commands


def plan(settings: Settings, binding_id: int) -> str:
    """Print the script for the write mode of the binding and write it to
    `./writeback-plans/<db>/<binding>.sql` (git-ignored)."""
    case = load(settings, binding_id)
    if case.row["db_kind"] == "postgres":
        statements = [s.as_string() for s in pg_statements(case)]
    else:
        client = ch_connect(case.src)
        try:
            statements = ch_statements(case, client)
        finally:
            client.close()
    who = "the DBA runs it" if case.mode == "D" else "the app runs it (`std writeback apply`)"
    head = f"-- std writeback plan: binding {binding_id}, database {case.row['db_name']}"
    script = "\n".join([f"{head}, mode {case.mode}: {who}", *(f"{s};" for s in statements)]) + "\n"
    file = Path(ENV_FILE).parent / PLAN_DIR / case.row["db_name"] / f"{binding_id}.sql"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(script, encoding="utf-8")
    return f"{script}-- written to {file}"


def missing_columns(case: Case) -> list[str]:
    """Which of the ID and status columns the input table lacks (read as the app user)."""
    row, wanted = case.row, [case.id_column, case.status_column]
    src = case.src
    if row["db_kind"] == "postgres":
        with pg.connect_source(src) as conn:
            table = pg_ident(row["schema_name"], row["table_name"]).as_string()
            have = {r[0] for r in conn.execute(PG_MISSING_SQL, [table, wanted]).fetchall()}
    else:
        client = ch_connect(src)
        try:
            found = client.query(
                CH_MISSING_SQL,
                parameters={"d": row["schema_name"], "t": row["table_name"], "n": wanted},
            ).result_rows
        finally:
            client.close()
        have = {r[0] for r in found}
    return [c for c in wanted if c not in have]


def run_own_ddl(case: Case) -> None:
    """Mode W: the app runs the statements of its own plan on the input database."""
    src = case.src
    if case.row["db_kind"] == "postgres":
        with pg.connect_source(src) as conn:
            for composed in pg_statements(case):
                conn.execute(composed)
        return
    if src.dict_password is None:
        raise PlanError(
            f"mode W on ClickHouse needs SRC_{case.row['db_name'].upper()}_DICT_PASSWORD in .env "
            f"(the password of user {DICT_USER}). Fix: set it, or ask the owner to confirm mode D"
        )
    client = ch_connect(src)
    try:
        for statement in ch_statements(case, client):
            client.command(
                statement.replace(
                    ch_str(DICT_PLACEHOLDER), ch_str(src.dict_password.get_secret_value())
                )
            )
    finally:
        client.close()


def apply(
    settings: Settings, binding_id: int, chunk_rows: int = CHUNK_ROWS, trigger: int | None = None
) -> str:
    """`std writeback apply`: the checks of step 1 (mode D, the DBA script has run; mode W, the app
    adds the columns itself), then the PostgreSQL write-back of `pg.py` (P1-S09) or the ClickHouse
    map refresh of `ch.py` (P1-S12). `trigger` is the event whose mapping change this writes
    (P3-S07): it goes into the payload of the `writeback.apply` event."""
    case = load(settings, binding_id)
    reason = in_place_reason(case.row) if case.in_place else None
    if reason:  # before any DDL: a table without a row key has no history and no undo (#128)
        raise BindingError(
            NO_KEY
            if reason == "no_row_key"
            else f"in-place correction is not possible for binding {binding_id} ({reason}). "
            "Fix: the owner confirms the column action without --in-place"
        )
    missing = missing_columns(case)
    if missing and case.mode == "D":
        raise PlanError(
            f"column {missing[0]} is missing from {case.row['schema_name']}."
            f"{case.row['table_name']}. Fix: run `std writeback plan --binding {binding_id}` and "
            "give the script to the DBA (mode D)"
        )
    if missing:
        run_own_ddl(case)
    if case.row["db_kind"] == "postgres":
        return pg.write_back(settings, case, chunk_rows, trigger)
    from standard.writeback import ch  # lazy: ch.py imports this module

    return ch.refresh(settings, case, trigger)
