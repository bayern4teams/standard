"""Distinct-value streaming of a binding into `work.observed_value`, `raw_variant`, `raw_cell`
(P1-S02; design.md D9, D12, D15; owner answers P1-Q1 (b) and P1-Q2 (a)).

The source is read once with a GROUP BY query, one block at a time (nothing but one batch of rows
is held in Python). Each run writes its counts into temp tables of the work connection, then one
merge per table sets `occurrences` to this run's counts. A value that left the source keeps its row
with `occurrences = 0`; rows are never deleted.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import batched
from typing import Any

import psycopg
from clickhouse_connect.driver.client import Client
from psycopg import sql
from psycopg.rows import tuple_row

from standard.db.ident import ch_ident, pg_ident
from standard.norm import norm_value
from standard.values.split import split_cell

ITERSIZE = 10_000  # rows per fetch of the PostgreSQL server-side cursor
BATCH = 5_000  # source rows per write to the work database
MULTI = ("json_array", "delimited")
CONTEXT_KEYS = ("country", "domain", "lei", "ror", "admin1", "city", "full_address")  # 20 §Context

# One source row: the raw value, its context (context key -> text or None), its row count.
Row = tuple[str, dict[str, str | None], int]


@dataclass(frozen=True)
class Binding:
    binding_id: int
    schema: str
    table: str
    column: str
    value_format: str
    delimiter: str | None
    context: dict[str, Any]


def context_hash(ctx: dict[str, Any]) -> str:
    """sha256 of the canonical JSON of a context; a binding without context has `{}`."""
    text = json.dumps(ctx, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        # a lone surrogate in a context (RT-1 shape): still one stable hash per context, so the
        # pair fails as a pair instead of killing the run (owner decision #284).
        data = text.encode("utf-8", "surrogatepass")
    return hashlib.sha256(data).hexdigest()


def _storable(text: str) -> bool:
    """PostgreSQL can store this text: no NUL byte and UTF-8-encodable (no lone surrogate) —
    the unstorable shapes of RT-1/RT-2 of evidence/P1-S02/REDTEAM.md."""
    if "\x00" in text:
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _escaped(text: str) -> str:
    """The storable stand-in of an unstorable text: its JSON spelling — pure ASCII, one-to-one,
    and still recognisable (`"Ru\\u0000st"`).
    ponytail: a real spelling equal to another value's spelling is a false merge here too."""
    return json.dumps(text, ensure_ascii=True)


def _context_failed(ctx: dict[str, Any]) -> bool:
    """True when some context string cannot be stored (the RT-2 NUL context)."""
    return any(v is not None and not _storable(v) for v in ctx.values())


def _context_json(ctx: dict[str, Any]) -> str:
    """The jsonb text of a context. An unstorable string stores its JSON spelling, so the row of
    a failed pair stays storable and queryable; its context_hash is of the ORIGINAL context."""
    clean = {k: v if v is None or _storable(v) else _escaped(v) for k, v in ctx.items()}
    return json.dumps(clean, ensure_ascii=False)


# --------------------------------------------------------------------------- the source query


def _context_columns(b: Binding) -> dict[str, str]:
    """context key -> SQL expression over `s` (and the join alias `j`), written by the owner."""
    columns: dict[str, str] = b.context.get("columns", {})
    unknown = sorted(set(columns) - set(CONTEXT_KEYS))
    if unknown:
        raise ValueError(
            f"binding {b.binding_id}: unknown context key {', '.join(unknown)}. "
            f"Fix: use only {', '.join(CONTEXT_KEYS)}"
        )
    return columns


CH_QUERY = (
    "SELECT {select} FROM {table} AS s {join}{array_join} "
    "WHERE {value} IS NOT NULL GROUP BY {group}"
)


def pg_query(b: Binding) -> sql.Composed:
    columns = _context_columns(b)
    native = b.value_format == "native_array"
    col = pg_ident(b.column)
    value = sql.SQL("u.e") if native else sql.SQL("s.{}").format(col)
    select: list[sql.Composable] = [sql.SQL("{}::text AS v").format(value)]
    select += [
        sql.SQL("({})::text AS {}").format(sql.SQL(expr), pg_ident(f"c_{key}"))
        for key, expr in columns.items()
    ]
    select.append(sql.SQL("count(*) AS n"))
    unnest = sql.SQL(", unnest(s.{}) AS u(e)").format(col) if native else sql.SQL("")
    where = sql.SQL("u.e") if native else sql.SQL("s.{}").format(col)
    return sql.SQL(
        "SELECT {select} FROM {table} s {join}{unnest} WHERE {where} IS NOT NULL GROUP BY {group}"
    ).format(
        select=sql.SQL(", ").join(select),
        table=pg_ident(b.schema, b.table),
        join=sql.SQL(b.context.get("join", "")),
        unnest=unnest,
        where=where,
        group=sql.SQL(", ").join(sql.Literal(i) for i in range(1, len(select))),
    )


def ch_query(b: Binding) -> str:
    """The same query for ClickHouse. `ifNull(toString(x), '')` makes NULL and '' one context unit
    there (P1-Q2 (a)); an array column is expanded with ARRAY JOIN."""
    columns = _context_columns(b)
    native = b.value_format == "native_array"
    value = "e" if native else f"s.{ch_ident(b.column)}"
    select = [f"toString({value}) AS v"]
    select += [
        f"ifNull(toString({expr}), '') AS {ch_ident(f'c_{key}')}" for key, expr in columns.items()
    ]
    select.append("count() AS n")
    array_join = f" ARRAY JOIN s.{ch_ident(b.column)} AS e" if native else ""
    return CH_QUERY.format(
        select=", ".join(select),
        table=f"{ch_ident(b.schema)}.{ch_ident(b.table)}",
        join=b.context.get("join", ""),
        array_join=array_join,
        value=value,
        group=", ".join(str(i) for i in range(1, len(select))),
    )


def _pg_rows(src: psycopg.Connection[Any], b: Binding) -> Iterator[Row]:
    """A read-only transaction with a named server-side cursor. `src` has no open transaction."""
    keys = list(_context_columns(b))
    with src.transaction():
        src.execute("SET TRANSACTION READ ONLY")
        with src.cursor(name="std_stream", row_factory=tuple_row) as cur:
            cur.itersize = ITERSIZE
            cur.execute(pg_query(b))
            for v, *ctx, n in cur:
                yield v, dict(zip(keys, ctx, strict=True)), n


def _ch_rows(src: Client, b: Binding) -> Iterator[Row]:
    keys = list(_context_columns(b))
    with src.query_row_block_stream(ch_query(b), settings={"readonly": 1}) as stream:
        for block in stream:
            for v, *ctx, n in block:
                yield v, dict(zip(keys, ctx, strict=True)), int(n)


# --------------------------------------------------------------------------- the work database


def _binding(work: psycopg.Connection[Any], binding_id: int) -> Binding:
    with work.cursor(row_factory=tuple_row) as cur:
        row = cur.execute(
            "SELECT schema_name, table_name, column_name, value_format, delimiter, context "
            "FROM work.source_binding WHERE binding_id = %s",
            [binding_id],
        ).fetchone()
    if row is None:
        raise ValueError(f"no binding {binding_id}. Fix: pass a binding_id of work.source_binding")
    if row[3] is None:
        raise ValueError(f"binding {binding_id} has no value_format. Fix: confirm the binding")
    return Binding(binding_id, *row)


TEMP_TABLES = (
    "CREATE TEMP TABLE run_values (seq bigint GENERATED ALWAYS AS IDENTITY, norm_value text, "
    "context_hash text, context text, display_value text, occurrences bigint, save_status text)",
    "CREATE TEMP TABLE run_variants (raw_value text, norm_value text, context_hash text, "
    "occurrences bigint, save_status text)",
    "CREATE TEMP TABLE run_cells (raw_cell text, context_hash text, split_status text, "
    "part_norms text[], occurrences bigint)",
)


def _load(work: psycopg.Connection[Any], b: Binding, rows: Iterable[Row]) -> None:
    """Split, normalize and add up one batch (at most BATCH rows), then COPY it into the temp
    tables. A value/cell that PostgreSQL cannot store is not dropped: it is added marked
    'failed' with the JSON spelling of its text, and the rest of the batch loads as if nothing
    happened (owner decision #284; stdwork 0019)."""
    # (norm, hash) -> [context json, display, n, save_status]
    values: dict[tuple[str, str], list[Any]] = {}
    # (raw part, norm, hash) -> [n, save_status]
    variants: dict[tuple[str, str, str], list[Any]] = {}
    cells: list[tuple[str, str, str, list[str], int]] = []

    def add(part: str, norm: str, h: str, ctx_json: str, n: int, status: str) -> None:
        entry = values.setdefault((norm, h), [ctx_json, part, 0, status])
        entry[2] += n
        spelling = variants.setdefault((part, norm, h), [0, status])
        spelling[0] += n

    for raw, ctx, n in rows:
        h = context_hash(ctx)
        failed = _context_failed(ctx)
        # a ClickHouse cell can itself hold a NUL: the marker key then stores the escape (RT-1's
        # source cells are plain ASCII, so its key stays verbatim, as the tests assert).
        key = raw if _storable(raw) else _escaped(raw)
        parts = split_cell(raw, b.value_format, b.delimiter) if b.value_format in MULTI else [raw]
        if parts is None:
            # unclear stores no value, but an unstorable context still poisons the cell's row
            cells.append((key, h, "failed" if failed else "unclear", [], n))
            continue
        if b.value_format in MULTI:
            # One unstorable part fails the WHOLE cell, no part of it is stored: the RT-1 rule is
            # "an unstorable cell leaves no decision unit". Mixed good+bad parts is an OPEN owner
            # question (evidence/P1-S02/progress.md, round-2 choice 3); cell-whole is kept.
            if failed or not all(_storable(p) for p in parts):
                cells.append((key, h, "failed", [], n))
                continue
            norms = [norm_value(p) for p in parts]
            cells.append((key, h, "ok", norms, n))
            for part, norm in zip(parts, norms, strict=True):
                add(part, norm, h, _context_json(ctx), n, "ok")
        else:
            norm = norm_value(raw)
            if failed or not (_storable(raw) and _storable(norm)):
                # the value-level marker: a placeholder observed_value (escaped columns) so the
                # failed raw_variant can keep the 0018 composite FK (progress.md, choice 2)
                add(_escaped(raw), _escaped(norm), h, _context_json(ctx), n, "failed")
            else:
                add(raw, norm, h, _context_json(ctx), n, "ok")
    with work.cursor() as cur:
        with cur.copy(
            "COPY run_values (norm_value, context_hash, context, display_value, occurrences, "
            "save_status) FROM STDIN"
        ) as copy:
            for (norm, h), (ctx_json, display, n, status) in values.items():
                copy.write_row((norm, h, ctx_json, display, n, status))
        with cur.copy(
            "COPY run_variants (raw_value, norm_value, context_hash, occurrences, save_status) "
            "FROM STDIN"
        ) as copy:
            for (part, norm, h), (n, status) in variants.items():
                copy.write_row((part, norm, h, n, status))
        with cur.copy(
            "COPY run_cells (raw_cell, context_hash, split_status, part_norms, occurrences) "
            "FROM STDIN"
        ) as copy:
            for cell in cells:
                copy.write_row(cell)


def _merge(work: psycopg.Connection[Any], binding_id: int) -> int:
    """Set the counts of this run in the three tables; returns the number of distinct values."""
    p = {"b": binding_id}
    work.execute("ANALYZE pg_temp.run_values")
    work.execute("ANALYZE pg_temp.run_variants")
    work.execute("ANALYZE pg_temp.run_cells")
    n = work.execute(
        "INSERT INTO work.observed_value "
        "(binding_id, norm_value, context_hash, context, display_value, occurrences) "
        "SELECT %(b)s, norm_value, context_hash, (array_agg(context ORDER BY seq))[1]::jsonb, "
        "(array_agg(display_value ORDER BY seq))[1], sum(occurrences) "
        "FROM pg_temp.run_values GROUP BY norm_value, context_hash "
        "ON CONFLICT (binding_id, work.text_sha256(norm_value), context_hash) "
        "DO UPDATE SET occurrences = EXCLUDED.occurrences, last_seen = now()",
        p,
    ).rowcount
    work.execute(
        "UPDATE work.observed_value o SET occurrences = 0 "
        "WHERE o.binding_id = %(b)s AND o.occurrences <> 0 AND NOT EXISTS "
        "(SELECT 1 FROM pg_temp.run_values r "
        "WHERE r.norm_value = o.norm_value AND r.context_hash = o.context_hash)",
        p,
    )
    work.execute(
        "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
        "occurrences, save_status) "
        "SELECT %(b)s, v.raw_value, v.context_hash, o.value_id, sum(v.occurrences), v.save_status "
        "FROM pg_temp.run_variants v JOIN work.observed_value o ON o.binding_id = %(b)s "
        "AND o.norm_value = v.norm_value AND o.context_hash = v.context_hash "
        "GROUP BY v.raw_value, v.context_hash, o.value_id, v.save_status "
        "ON CONFLICT (binding_id, work.text_sha256(raw_value), context_hash) "
        "DO UPDATE SET value_id = EXCLUDED.value_id, occurrences = EXCLUDED.occurrences, "
        "save_status = EXCLUDED.save_status",
        p,
    )
    work.execute(
        "UPDATE work.raw_variant w SET occurrences = 0 "
        "WHERE w.binding_id = %(b)s AND w.occurrences <> 0 AND NOT EXISTS "
        "(SELECT 1 FROM pg_temp.run_variants v "
        "WHERE v.raw_value = w.raw_value AND v.context_hash = w.context_hash)",
        p,
    )
    work.execute(
        "INSERT INTO work.raw_cell "
        "(binding_id, raw_cell, context_hash, part_value_ids, split_status, occurrences) "
        "SELECT %(b)s, c.raw_cell, c.context_hash, ARRAY(SELECT o.value_id "
        "FROM unnest(c.part_norms) WITH ORDINALITY AS p(norm, ord) "
        "JOIN work.observed_value o ON o.binding_id = %(b)s "
        "AND work.text_sha256(o.norm_value) = work.text_sha256(p.norm) AND o.norm_value = p.norm "
        "AND o.context_hash = c.context_hash ORDER BY p.ord), c.split_status, c.occurrences "
        "FROM pg_temp.run_cells c "
        "ON CONFLICT (binding_id, work.text_sha256(raw_cell), context_hash) DO UPDATE SET "
        "part_value_ids = EXCLUDED.part_value_ids, split_status = EXCLUDED.split_status, "
        "occurrences = EXCLUDED.occurrences",
        p,
    )
    work.execute(
        "UPDATE work.raw_cell w SET occurrences = 0 "
        "WHERE w.binding_id = %(b)s AND w.occurrences <> 0 AND NOT EXISTS "
        "(SELECT 1 FROM pg_temp.run_cells c "
        "WHERE c.raw_cell = w.raw_cell AND c.context_hash = w.context_hash)",
        p,
    )
    return n


def ingest(work: psycopg.Connection[Any], b: Binding, rows: Iterable[Row]) -> int:
    """Write the rows of one run in one transaction; a failure leaves nothing changed. Returns
    the number of distinct (norm_value, context) pairs of the run."""
    with work.transaction():
        for statement in TEMP_TABLES:
            work.execute(statement)
        for batch in batched(rows, BATCH, strict=False):
            _load(work, b, batch)
        n = _merge(work, b.binding_id)
        work.execute("DROP TABLE pg_temp.run_values, pg_temp.run_variants, pg_temp.run_cells")
    return n


def stream_binding(
    work: psycopg.Connection[Any], source: psycopg.Connection[Any] | Client, binding_id: int
) -> int:
    """Stream the distinct values of a binding from `source` (a PostgreSQL connection or a
    ClickHouse client, no open transaction) into the work database; returns the number of
    distinct (norm_value, context) pairs. The source sees only SELECT: PostgreSQL in a read-only
    transaction, ClickHouse with `readonly=1`."""
    b = _binding(work, binding_id)
    rows = _ch_rows(source, b) if isinstance(source, Client) else _pg_rows(source, b)
    return ingest(work, b, rows)
