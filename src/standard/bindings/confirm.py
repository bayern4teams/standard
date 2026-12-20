"""`std bindings list|confirm|reject|set-context` and the check that gates `std run`
(20-phase-1.md P1-S03; design.md D8, D11, #3, #126).

Nothing runs on a binding that is not confirmed (`require_confirmed`). `confirm`, `reject` and
`set-context` are owner-only (02 §4): `--actor-type human`, a terminal, and a typed confirmation
printed by the command. The context is written by the owner and never generated from data (D11);
before it is stored it must pass the plan's checks (`validate_context`).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import clickhouse_connect
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from standard import events
from standard.config import Settings, SourceDbSettings
from standard.db.ident import ch_ident, pg_ident
from standard.values.stream import CONTEXT_KEYS, Binding, ch_query, pg_query
from standard.vocab import require_owner

FORMATS = ("atomic", "json_array", "native_array")
CONTEXT_PARTS = ("columns", "join", "ch_context_dicts")
DICT_KEYS = {"name", "table", "key", "attr", "source_key"}
# Text that hides the rest of a generated query (red team round 1, RT[1d]): `--` to the end of
# the line, `/*` ... `*/` across lines. Together with `;` these are refused in every context text.
COMMENT_MARKERS = ("--", "/*", "*/")
SELECT_SQL = sql.SQL(
    "SELECT b.binding_id, b.schema_name, b.table_name, b.column_name, b.entity_type, "
    "b.value_format, b.delimiter, b.context, b.status, d.name AS db_name, "
    "b.row_key, b.data_type, d.kind AS db_kind "
    "FROM work.source_binding b JOIN work.source_db d USING (db_id)"
)
GET_SQL = sql.SQL("{} WHERE b.binding_id = %s").format(SELECT_SQL)
LIST_SQL = sql.SQL("{} WHERE (%s::text IS NULL OR b.status = %s) ORDER BY b.binding_id").format(
    SELECT_SQL
)
CONFIRM_SQL = (
    "UPDATE work.source_binding SET entity_type = %s, value_format = %s, delimiter = %s, "
    "status = 'confirmed', event_id = %s WHERE binding_id = %s"
)
REJECT_SQL = (
    "UPDATE work.source_binding SET status = 'rejected', event_id = %s WHERE binding_id = %s"
)
CH_COUNT = "SELECT count() FROM {t} AS s {j}"
CH_DICT_COUNT = "SELECT count(), uniqExact({key}) FROM {t}"
CONTEXT_SQL = "UPDATE work.source_binding SET context = %s WHERE binding_id = %s"


class BindingError(Exception):
    """A command that cannot go on. The message says how to fix it (J11)."""


def get_binding(work: psycopg.Connection[Any], binding_id: int) -> dict[str, Any]:
    with work.cursor(row_factory=dict_row) as cur:
        row = cur.execute(GET_SQL, [binding_id]).fetchone()
    if row is None:
        raise BindingError(
            f"no binding {binding_id}. Fix: take an ID from `std bindings list` "
            "(`std bindings suggest --db NAME` creates them)"
        )
    return row


def require_confirmed(settings: Settings, binding_id: int) -> None:
    """Raise unless the binding exists and is confirmed (D8: nothing runs on any other)."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = get_binding(work, binding_id)
    if row["status"] != "confirmed":
        raise BindingError(
            f"binding not confirmed: binding {binding_id} is {row['status']}. Fix: the owner "
            f"confirms it in a terminal with `std bindings confirm --binding {binding_id} "
            "--type T --format atomic --actor NAME --actor-type human`"
        )


_UNSAFE_RENDER = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]")


def render_field(text: str) -> str:
    """One rendered field of `std bindings list` (and of the suggest report) on one line (red
    team round 1, RT[2c]): a source name holding a control character (a newline forges a row, a
    tab forges a column) prints as its quoted JSON spelling — pure ASCII, one-to-one, still
    recognisable, the pattern of `values.stream._escaped` for unstorable texts. A plain name
    prints as written."""
    return json.dumps(text, ensure_ascii=True) if _UNSAFE_RENDER.search(text) else text


def list_bindings(settings: Settings, status: str | None) -> str:
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        rows = work.execute(LIST_SQL, [status, status]).fetchall()
    head = "binding_id\tdb\tcolumn\tentity_type\tvalue_format\tstatus"
    lines = [
        "\t".join(
            (
                str(r[0]),
                render_field(r[9]),
                render_field(f"{r[1]}.{r[2]}.{r[3]}"),
                render_field(r[4] or "none"),
                render_field(r[5]),
                render_field(r[8]),
            )
        )
        for r in rows
    ]
    return "\n".join([head, *lines])


def typed(expected: str) -> None:
    """Print the confirmation and require the owner to type it exactly (02 §4)."""
    print(f"To confirm, type exactly: {expected}", flush=True)
    try:
        answer = input("> ")
    except EOFError:
        answer = ""
    if answer != expected:
        raise BindingError(f"not confirmed: the text was not {expected!r}. Fix: run it again")


def echo(expected: str, given: str) -> None:
    """The web leg of the typed challenge (P3-S13, ruling (d)): the server recomputed
    `expected`, the client echoed `given`; an unequal echo stops the command before any
    write. The CLI's `typed()` gate itself is untouched."""
    if given != expected:
        raise BindingError(f"not confirmed: the text was not {expected!r}. Fix: run it again")


def challenge_confirm(binding_id: int, entity_type: str, fmt: str) -> str:
    """The ONE phrase of a confirm — `typed()` and the web endpoint share it (never the
    client's copy)."""
    return f"confirm binding {binding_id} {entity_type} {fmt}"


def challenge_reject(binding_id: int) -> str:
    return f"reject binding {binding_id}"


def challenge_set_context(binding_id: int, sha: str) -> str:
    return f"set context {binding_id} {sha}"


def _format(fmt: str) -> tuple[str, str | None]:
    """`--format` -> (value_format, delimiter): `delimited:<sep>` carries its separator."""
    if fmt in FORMATS:
        return fmt, None
    kind, _, sep = fmt.partition(":")
    if kind == "delimited" and sep:
        return "delimited", sep
    raise BindingError(
        f"unknown --format {fmt!r}. Fix: use atomic, json_array, native_array or delimited:<sep>, "
        "for example delimited:|"
    )


def _check_type(settings: Settings, entity_type: str) -> None:
    """The entity type is checked here: stdwork has no cross-database FK to `ref.entity_type`."""
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        known = [r[0] for r in ref.execute("SELECT code FROM ref.entity_type ORDER BY 1")]
    if entity_type not in known:
        raise BindingError(
            f"unknown entity type {entity_type!r}. Fix: use one of {', '.join(known)}"
        )


def confirm(
    settings: Settings,
    binding_id: int,
    entity_type: str,
    fmt: str,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: confirm a binding as `entity_type` in `fmt`. A stored context is validated
    again (the plan: "when the binding is confirmed, the app validates"); a `ch_context_dicts`
    that fails now is dropped from it. `web` (P3-S13): the console path — the installation
    token has already passed the server's gate (standing in for the TTY gate) and `web` is
    the client's echo, checked against the phrase THIS server recomputes; the write happens
    only on an exact match."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise BindingError("std bindings confirm needs --actor NAME. Fix: pass your name")
    value_format, delimiter = _format(fmt)
    _check_type(settings, entity_type)
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        row = get_binding(work, binding_id)
        expected = challenge_confirm(binding_id, entity_type, fmt)
        if web is None:
            typed(expected)
        else:
            echo(expected, web)
        apply_confirmed(
            work,
            settings,
            row,
            entity_type,
            value_format,
            delimiter,
            actor,
            via="web" if web is not None else None,
        )
    return f"binding {binding_id} confirmed as {entity_type} ({fmt})"


def apply_confirmed(
    work: psycopg.Connection[Any],
    settings: Settings,
    row: dict[str, Any],
    entity_type: str,
    value_format: str,
    delimiter: str | None,
    actor: str,
    via: str | None = None,
) -> None:
    """The ONE apply path of a confirm (P3-S12): single `confirm`, `confirm-batch` and the
    `review` wizard all land here — the stored context is validated again, the `binding.confirm`
    event is recorded and `CONFIRM_SQL` runs, inside the CALLER's transaction (a batch aborts
    all-or-nothing by rolling this transaction back)."""
    binding_id = int(row["binding_id"])
    context = row["context"]
    if context:
        context = validate_context(settings, row, context)
    if context != row["context"]:
        work.execute(CONTEXT_SQL, [Jsonb(context), binding_id])
    event = events.record(
        work,
        events.Actor(actor, "human"),
        "binding.confirm",
        "binding",
        str(binding_id),
        evidence={"schema": row["schema_name"], "table": row["table_name"]},
        payload={
            "entity_type": entity_type,
            "value_format": value_format,
            "delimiter": delimiter,
            **({"via": via} if via else {}),
        },
    )
    work.execute(CONFIRM_SQL, [entity_type, value_format, delimiter, event, binding_id])


def reject(
    settings: Settings,
    binding_id: int,
    reason: str | None,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: reject a binding. `web` is the P3-S13 console echo (see `confirm`)."""
    if web is None:
        require_owner(actor_type)
    if not actor or not reason:
        raise BindingError("std bindings reject needs --actor NAME and --reason R. Fix: pass both")
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        get_binding(work, binding_id)
        expected = challenge_reject(binding_id)
        if web is None:
            typed(expected)
        else:
            echo(expected, web)
        apply_rejected(work, binding_id, reason, actor, via="web" if web is not None else None)
    return f"binding {binding_id} rejected"


def apply_rejected(
    work: psycopg.Connection[Any],
    binding_id: int,
    reason: str,
    actor: str,
    via: str | None = None,
) -> None:
    """The ONE apply path of a reject (P3-S12): `reject` and the `review` wizard land here,
    inside the caller's transaction."""
    event = events.record(
        work,
        events.Actor(actor, "human"),
        "binding.reject",
        "binding",
        str(binding_id),
        reason=reason,
        payload={"via": via} if via else None,
    )
    work.execute(REJECT_SQL, [event, binding_id])


# --------------------------------------------------------------------------- the context


def set_context(
    settings: Settings,
    binding_id: int,
    file: Path,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: store the context of a binding after the plan's checks. `file` holds the JSON
    object of the plan's "Binding context" (`columns`, `join`, `ch_context_dicts`). Records
    `binding.set_context` (owner decision of 2026-11-11) with the file's SHA-256 and the context
    as stored. `web` is the P3-S13 console echo (see `confirm`)."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise BindingError("std bindings set-context needs --actor NAME. Fix: pass your name")
    try:
        data = file.read_bytes()
    except OSError as exc:
        raise BindingError(
            f"cannot read {file} ({exc.strerror}). "
            "Fix: pass the context JSON file with --context-sql"
        ) from exc
    text = data.decode("utf-8", "replace")
    try:
        context = json.loads(text)
    except ValueError as exc:
        raise BindingError(
            f"{file} is not JSON ({exc}). Fix: write the object of the plan"
        ) from exc
    if not isinstance(context, dict) or set(context) - set(CONTEXT_PARTS):
        raise BindingError(
            f"{file} must be a JSON object with the keys {', '.join(CONTEXT_PARTS)} only"
        )
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        context = validate_context(settings, get_binding(work, binding_id), context)
        sha = hashlib.sha256(data).hexdigest()
        expected = challenge_set_context(binding_id, sha)
        if web is None:
            typed(expected)
        else:
            echo(expected, web)
        events.record(
            work,
            events.Actor(actor, "human"),
            "binding.set_context",
            "binding",
            str(binding_id),
            payload={
                "sha256": sha,
                "context": context,
                **({"via": "web"} if web is not None else {}),
            },
        )
        work.execute(CONTEXT_SQL, [Jsonb(context), binding_id])
    return f"binding {binding_id}: context stored (sha256 {sha})"


def _one_line(exc: Exception, settings: Settings) -> str:
    from standard.cli import redact  # lazy: cli imports this module

    lines = redact(str(exc), settings).strip().splitlines()
    return lines[0] if lines else type(exc).__name__


def validate_context(
    settings: Settings, row: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    """The plan's checks, on the input database and read-only: the full stream query runs with
    `LIMIT 0` (an error means refused, with the database's message), and the join gives exactly
    one row per source row (`count(*)` of the joined select equals `count(*)` of the table).
    Returns the context to store: on ClickHouse, when a `ch_context_dicts` table fails
    `count() = uniqExact(key)`, the context for ALIAS is dropped (#126) and the owner is told.
    ponytail: `ch_context_dicts` of a PostgreSQL binding is stored as written, unchecked; nothing
    reads it there."""
    dicts = context.get("ch_context_dicts", [])
    if not isinstance(dicts, list) or not all(
        isinstance(d, dict)
        and set(d) == DICT_KEYS
        and all(isinstance(v, str) for v in d.values())
        and "." in d["table"]
        for d in dicts
    ):
        raise BindingError(
            "ch_context_dicts must be a list of objects with the text keys "
            f"{', '.join(sorted(DICT_KEYS))}, and table as db.table. Fix: correct the context file"
        )
    _check_texts(context, dicts)
    src = settings.sources.get(row["db_name"])
    if src is None:
        raise BindingError(
            f"no input database '{row['db_name']}' in .env. Fix: add its SRC_* block to .env"
        )
    b = Binding(
        row["binding_id"],
        row["schema_name"],
        row["table_name"],
        row["column_name"],
        row["value_format"] or "atomic",
        row["delimiter"],
        context,
    )
    try:
        failed: list[str] = []
        if src.kind == "postgres":
            joined, table = _pg_check(src, b)
        else:
            joined, table, failed = _ch_check(src, b)
    except (psycopg.Error, ValueError) as exc:
        raise BindingError(
            f"the context was refused by the database: {_one_line(exc, settings)}. "
            "Fix: correct the expressions or the join"
        ) from exc
    if joined != table:
        raise BindingError(
            f"the context join gives {joined} rows for {table} source rows; it must give exactly "
            "one row per source row. Fix: join on a key that is unique in the joined table"
        )
    if not failed:
        return context
    print(
        f"the context for ALIAS is dropped (ch_context_dicts is not stored): {'; '.join(failed)}. "
        "Context-dependent values will show `ambiguous` in ClickHouse. Fix: make the key unique "
        "in that table, then run `std bindings set-context` again",
        flush=True,
    )
    return {k: v for k, v in context.items() if k != "ch_context_dicts"}


def _check_texts(context: dict[str, Any], dicts: list[Any]) -> None:
    """Every string that becomes SQL is text, holds no `;` and no SQL comment (`--`, `/*`, `*/`:
    a comment hides the `LIMIT 0` of the check and the runtime WHERE of the stream query),
    checked on the decoded JSON (a `;` written as the escape `\\u003b` is a `;` too, a `--` as
    `\\u002d\\u002d` is a comment too); the plan: any text with `;` is refused. Each entry is
    checked under its own name and the plan's context keys are enforced here (red team round 2,
    N1: the merged `texts` map let a `columns` key named `ch_context_dicts` shadow the dicts
    scan; the refusal must not depend on the stream layer running later)."""
    columns = context.get("columns", {})
    if not isinstance(columns, dict):
        raise BindingError('"columns" must be an object of text expressions. Fix: correct it')
    unknown = sorted(set(columns) - set(CONTEXT_KEYS))
    if unknown:
        raise BindingError(
            f"unknown context key {', '.join(unknown)}. Fix: use only {', '.join(CONTEXT_KEYS)}"
        )
    texts: list[tuple[str, Any]] = [("ch_context_dicts", dicts), *sorted(columns.items())]
    if "join" in context:
        texts.append(("join", context["join"]))
    for field, value in texts:
        if field != "ch_context_dicts" and not isinstance(value, str):
            raise BindingError(f'"{field}" must be text. Fix: write it as a JSON string')
    for field, value in texts:
        blob = json.dumps(value)
        marker = next((m for m in (";", *COMMENT_MARKERS) if m in blob or m in field), None)
        if marker is not None:
            raise BindingError(
                f'"{field}" contains a {marker!r}. Fix: remove it; the context is one expression '
                "per key and one join, never a second statement and never a comment"
            )


def _pg_check(src: SourceDbSettings, b: Binding) -> tuple[int, int]:
    count = sql.SQL("SELECT count(*) FROM {t} s {j}")
    table = pg_ident(b.schema, b.table)
    with (
        psycopg.connect(
            host=src.host,
            port=src.port,
            dbname=src.database,
            user=src.user,
            password=src.password.get_secret_value(),
            autocommit=True,
        ) as conn,
        conn.transaction(),
    ):
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute(sql.SQL("{} LIMIT 0").format(pg_query(b)))
        joined = conn.execute(count.format(t=table, j=sql.SQL(b.context.get("join", ""))))
        plain = conn.execute(count.format(t=table, j=sql.SQL("")))
        return joined.fetchone()[0], plain.fetchone()[0]  # type: ignore[index]


def _ch_check(src: SourceDbSettings, b: Binding) -> tuple[int, int, list[str]]:
    """(rows of the joined select, rows of the table, the `ch_context_dicts` tables whose key is
    not unique, each with its counts)."""
    client = clickhouse_connect.get_client(
        host=src.host,
        port=src.port,
        username=src.user,
        password=src.password.get_secret_value(),
        database=src.database,
        secure=src.secure,
    )
    table = f"{ch_ident(b.schema)}.{ch_ident(b.table)}"

    def first_row(query: str) -> tuple[int, ...]:
        with client.query_row_block_stream(query, settings={"readonly": 1}) as stream:
            return tuple(int(x) for x in next(iter(stream))[0])

    try:
        with client.query_row_block_stream(
            ch_query(b) + " LIMIT 0", settings={"readonly": 1}
        ) as stream:
            for _ in stream:
                pass
        (joined,) = first_row(CH_COUNT.format(t=table, j=b.context.get("join", "")))
        (plain,) = first_row(CH_COUNT.format(t=table, j=""))
        failed: list[str] = []
        for d in b.context.get("ch_context_dicts", []):
            # ponytail: a database name with a dot is not supported; split on the first dot.
            db, _, name = d["table"].partition(".")
            n, uniq = first_row(
                CH_DICT_COUNT.format(key=ch_ident(d["key"]), t=f"{ch_ident(db)}.{ch_ident(name)}")
            )
            if n != uniq:
                failed.append(f"{d['table']} has {n} rows but {uniq} distinct {d['key']}")
        return joined, plain, failed
    except Exception as exc:  # ponytail: the driver raises its own error types
        raise ValueError(str(exc)) from exc
    finally:
        client.close()
