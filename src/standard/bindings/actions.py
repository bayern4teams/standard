"""Write modes and column actions (20-phase-1.md P1-S04; design.md D16, D19, #37, #47, #128).

`detect_write_mode` stores `W` or `D` for an input database from the rights of the app user
(`R` is never detected: only the owner sets it, `confirm_write_mode`). `require_write_mode` is the
guard every `writeback` function calls before it opens a connection with write intent. `suggest`
and `confirm` handle the ID and status columns of a binding and in-place correction.
"""

from __future__ import annotations

from typing import Any

import clickhouse_connect
import psycopg

from standard import events
from standard.bindings.confirm import BindingError, echo, get_binding, require_confirmed, typed
from standard.config import Settings, SourceDbSettings
from standard.db.ident import IdentifierError, ch_ident, std_column_names
from standard.vocab import require_owner

MODES = ("D", "W", "R")
IN_PLACE_PG_TYPES = ("text", "character varying", "character")  # text-like, not json or arrays
SYSTEM = events.Actor("std", "system")
MODE_R = "database {} is read-only (mode R); results stay in stdwork"
NO_KEY = (
    "in-place correction needs a primary key or unique NOT NULL key (#128); ask the DBA to add one"
)

DB_SQL = "SELECT db_id, kind, write_mode_detected FROM work.source_db WHERE name = %s"
BOUND_SQL = (
    "SELECT DISTINCT schema_name, table_name FROM work.source_binding "
    "WHERE db_id = %s AND status <> 'rejected' ORDER BY 1, 2"
)
DETECTED_SQL = "UPDATE work.source_db SET write_mode_detected = %s WHERE db_id = %s"
CONFIRM_MODE_SQL = (
    "UPDATE work.source_db SET write_mode = %s, write_mode_event_id = %s WHERE db_id = %s"
)
# The tables of the unnest that `current_user` owns or is a member of the owner role of (D19).
PG_OWNED_SQL = (
    "SELECT count(*) FROM unnest(%s::text[], %s::text[]) AS b(schema_name, table_name) "
    "JOIN pg_tables pt ON pt.schemaname = b.schema_name AND pt.tablename = b.table_name "
    "WHERE pg_has_role(current_user, pt.tableowner, 'MEMBER')"
)
CH_CHECK = "CHECK GRANT {}"
CH_STD_GRANTS = ("CREATE DICTIONARY", "CREATE TABLE")  # on database `std` (D19)
ACTION_SQL = "SELECT status FROM work.column_action WHERE binding_id = %s"
UPSERT_SQL = (
    "INSERT INTO work.column_action (binding_id, add_id_columns, in_place_correction, "
    "id_column_name, status_column_name, status, event_id) "
    "VALUES (%s, true, %s, %s, %s, 'suggested', %s) "
    "ON CONFLICT (binding_id) DO UPDATE SET in_place_correction = EXCLUDED.in_place_correction, "
    "id_column_name = EXCLUDED.id_column_name, status_column_name = EXCLUDED.status_column_name, "
    "event_id = EXCLUDED.event_id"
)
CONFIRM_ACTION_SQL = (
    "UPDATE work.column_action SET in_place_correction = %s, status = 'confirmed', "
    "event_id = %s WHERE binding_id = %s"
)


class WriteModeError(Exception):
    """A write that the write mode of the database does not allow."""


def _source(settings: Settings, work: psycopg.Connection[Any], name: str) -> tuple[Any, ...]:
    """(db_id, kind, write_mode_detected, the .env block) of an input database."""
    row = work.execute(DB_SQL, [name]).fetchone()
    src = settings.sources.get(name)
    if row is None or src is None:
        raise BindingError(
            f"no input database '{name}'. Fix: add the SRC_{name.upper()}_* block to .env, then "
            f"run `std profile run --db {name}` and `std bindings suggest --db {name}`"
        )
    return (*row, src)


# --------------------------------------------------------------------------- write mode


def _pg_mode(src: SourceDbSettings, tables: list[tuple[str, str]]) -> str:
    with psycopg.connect(
        host=src.host,
        port=src.port,
        dbname=src.database,
        user=src.user,
        password=src.password.get_secret_value(),
        autocommit=True,
    ) as conn:
        owned = conn.execute(PG_OWNED_SQL, [[s for s, _ in tables], [t for _, t in tables]])
        return "W" if owned.fetchone()[0] == len(tables) else "D"  # type: ignore[index]


def ch_connect(src: SourceDbSettings) -> Any:
    """A ClickHouse client for an input database (P1-S04, reused by `writeback`)."""
    return clickhouse_connect.get_client(
        host=src.host,
        port=src.port,
        username=src.user,
        password=src.password.get_secret_value(),
        database=src.database,
        secure=src.secure,
    )


def _ch_mode(src: SourceDbSettings, tables: list[tuple[str, str]]) -> str:
    """`CHECK GRANT` answers for the app user with roles, wildcards and `GRANT ALL` resolved, which
    a read of `system.grants` does not."""
    client = ch_connect(src)
    checks = [f"ALTER ADD COLUMN ON {ch_ident(s)}.{ch_ident(t)}" for s, t in tables]
    checks += [f"{g} ON std.*" for g in CH_STD_GRANTS]

    def granted(statement: str) -> bool:
        return str(client.command(statement)) == "1"

    try:
        allowed = all(granted(CH_CHECK.format(c)) for c in checks)
    finally:
        client.close()
    return "W" if allowed else "D"


def detect_write_mode(settings: Settings, name: str) -> str:
    """`W` if the app user can add columns to every bound table (and, on ClickHouse, create the
    objects of `std`), else `D`; stored in `write_mode_detected`. No bound table gives `D`: nothing
    shows the user may write. ponytail: a rejected binding does not count as bound."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        db_id, kind, _, src = _source(settings, work, name)
        tables = [tuple(r) for r in work.execute(BOUND_SQL, [db_id]).fetchall()]
        mode = "D"
        if tables:
            mode = (_pg_mode if kind == "postgres" else _ch_mode)(src, tables)
        work.execute(DETECTED_SQL, [mode, db_id])
    return (
        f"{name}: write mode {mode} detected (the owner sets the mode with `std writemode confirm`)"
    )


def challenge_write_mode(name: str, mode: str) -> str:
    """The ONE phrase of a writemode confirm — `typed()` and the web endpoint share it."""
    return f"confirm writemode {name} {mode}"


def confirm_write_mode(
    settings: Settings,
    name: str,
    mode: str | None,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: set `write_mode` (D, W or R) and record `writemode.confirm`. `web` is the
    P3-S13 console echo (see `confirm.confirm`)."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise BindingError("std writemode confirm needs --actor NAME. Fix: pass your name")
    if mode not in MODES:
        raise BindingError(f"--mode must be one of {', '.join(MODES)}. Fix: pass --mode D, W or R")
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        db_id, _, detected, _ = _source(settings, work, name)
        expected = challenge_write_mode(name, str(mode))
        if web is None:
            typed(expected)
        else:
            echo(expected, web)
        event = events.record(
            work,
            events.Actor(actor, "human"),
            "writemode.confirm",
            "source_db",
            name,
            payload={
                "mode": mode,
                "detected": detected,
                **({"via": "web"} if web is not None else {}),
            },
        )
        work.execute(CONFIRM_MODE_SQL, [mode, event, db_id])
    return f"{name}: write mode {mode} confirmed"


def require_write_mode(settings: Settings, db: str, allowed: set[str]) -> None:
    """Raise `WriteModeError` unless the confirmed write mode of `db` is in `allowed`. Reads only
    stdwork: the guard opens no connection to the input database (D19)."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = work.execute("SELECT write_mode FROM work.source_db WHERE name = %s", [db]).fetchone()
    mode = row[0] if row else None
    if mode in allowed:
        return
    if mode == "R":
        raise WriteModeError(MODE_R.format(db))
    raise WriteModeError(
        f"database {db} has no confirmed write mode that allows this. Fix: the owner runs "
        f"`std writemode detect --db {db}` and `std writemode confirm --db {db} --mode D|W` in a "
        "terminal"
    )


# --------------------------------------------------------------------------- column actions


def in_place_reason(row: dict[str, Any]) -> str | None:
    """Why in-place correction is not possible for the binding, or None if it is (D16, #128)."""
    if row["value_format"] != "atomic":
        return "not_atomic"
    if row["db_kind"] != "postgres":
        return "not_postgres"
    if row["row_key"] is None:
        return "no_row_key"
    if row["data_type"] not in IN_PLACE_PG_TYPES:
        return "not_text"
    if row["column_name"] in row["row_key"]:  # the history finds a row again by its key (RT-2)
        return "bound_column_in_row_key"
    return None


def suggest(settings: Settings, binding_id: int) -> str:
    """Store the column action of a confirmed binding as `suggested`: the ID and status columns,
    and in-place correction if `in_place_reason` finds no reason against it. A confirmed action
    stays as the owner set it."""
    require_confirmed(settings, binding_id)
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = get_binding(work, binding_id)
        try:
            id_name, status_name = std_column_names(row["column_name"])
        except IdentifierError as exc:
            raise BindingError(str(exc)) from exc
        existing = work.execute(ACTION_SQL, [binding_id]).fetchone()
        if existing and existing[0] == "confirmed":
            return f"binding {binding_id}: the column action is already confirmed, left as it is"
        reason = in_place_reason(row)
        event = events.record(
            work,
            SYSTEM,
            "action.suggest",
            "binding",
            str(binding_id),
            payload={"add_id_columns": True, "in_place_correction": reason is None},
        )
        work.execute(UPSERT_SQL, [binding_id, reason is None, id_name, status_name, event])
    line = f"binding {binding_id}: add_id_columns=true, columns {id_name} and {status_name}, "
    return line + (
        "in_place_correction=true" if reason is None else f"in_place_correction=false ({reason})"
    )


def confirm_action(
    settings: Settings,
    binding_id: int,
    in_place: bool,
    actor: str | None,
    actor_type: str | None,
) -> str:
    """Owner-only: confirm the suggested column action, with or without in-place correction, and
    record `action.confirm`."""
    require_owner(actor_type)
    if not actor:
        raise BindingError("std actions confirm needs --actor NAME. Fix: pass your name")
    require_confirmed(settings, binding_id)  # D8: nothing runs on a binding that is not confirmed
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = get_binding(work, binding_id)
        if work.execute(ACTION_SQL, [binding_id]).fetchone() is None:
            raise BindingError(
                f"binding {binding_id} has no suggested column action. Fix: run "
                f"`std actions suggest --binding {binding_id}` first"
            )
        reason = in_place_reason(row) if in_place else None
        if reason == "no_row_key":
            raise BindingError(NO_KEY)
        if reason:
            raise BindingError(
                f"in-place correction is not possible for binding {binding_id} ({reason}). "
                "Fix: confirm without --in-place"
            )
        typed(f"confirm action {binding_id} add-id-columns" + (" in-place" if in_place else ""))
        id_name, status_name = std_column_names(row["column_name"])
        event = events.record(
            work,
            events.Actor(actor, "human"),
            "action.confirm",
            "binding",
            str(binding_id),
            payload={
                "add_id_columns": True,
                "in_place_correction": in_place,
                "id_column_name": id_name,
                "status_column_name": status_name,
            },
        )
        work.execute(CONFIRM_ACTION_SQL, [in_place, event, binding_id])
    flag = str(in_place).lower()
    return f"binding {binding_id}: column action confirmed (in_place_correction={flag})"
