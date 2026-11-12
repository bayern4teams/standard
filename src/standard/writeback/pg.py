"""PostgreSQL chunked write-back of the ID and status columns (20-phase-1.md P1-S09; design.md
D14, D15, #31, #119).

`write_back` copies the target mapping of a binding from stdwork into a temporary table of the
source database, then updates the source table in place in chunks by physical block range
(`ctid`), one transaction per chunk. Between chunks mode W vacuums the table, mode D waits for
autovacuum (#119). The mapping of a batch is stored in `work.write_history_key` before the first
UPDATE, and a resumed batch reads it from there, so a crash never changes what a batch writes.
The module holds no DDL that rewrites a table: the table is only ever updated in place.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from standard import events
from standard.config import Settings, SourceDbSettings
from standard.db.ident import pg_ident

if TYPE_CHECKING:
    from standard.writeback.ddl import Case

SYSTEM = events.Actor("std", "system")
WAIT_ENV = "STD_AUTOVACUUM_MAX_WAIT_S"
CRASH_ENV = "STD_TEST_CRASH_AFTER_CHUNK"  # test seam: die after chunk N is committed and counted
WAIT_DEFAULT_S = 1800  # a starting value (#119)
POLL_S = 5
LAST_CHUNK_EXTRA_BLOCKS = 1000  # pages that concurrent inserts add during the run
FALLBACK_ROWS_PER_BLOCK = 100  # ponytail: used when the table was never analyzed (no reltuples)
EXIT_CRASH = 70
LOCK_CLASS = 0x57424B  # first key of the advisory lock `apply` holds per binding
# The status text of a mapping state (#38): an unresolved value is written as needs_review.
STATUS_OF_STATE = {
    "resolved": "resolved",
    "needs_review": "needs_review",
    "unresolved": "needs_review",
    "ambiguous": "ambiguous",
    "invalid": "invalid",
}
UNCLEAR = {"entity_ids": [], "statuses": ["needs_review"]}

LOCK_SQL = "SELECT pg_try_advisory_lock(%s, %s::int)"
OPEN_BATCH_SQL = (
    "SELECT b.batch_id, b.chunk_rows, b.chunks_total, b.chunks_done, e.payload "
    "FROM work.write_batch b JOIN work.decision_event e USING (event_id) "
    "WHERE b.binding_id = %s AND b.kind = 'id_status' "
    "AND b.status IN ('running', 'waiting_vacuum') "
    "ORDER BY b.batch_id DESC LIMIT 1"
)
INSERT_BATCH_SQL = (
    "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, chunks_total, status) "
    "VALUES (%s, 'id_status', %s, %s, %s, 'running') RETURNING batch_id"
)
COPY_KEYS_SQL = (
    "COPY work.write_history_key (batch_id, raw_value, context, old_entity, new_entity) FROM STDIN"
)
BATCH_KEYS_SQL = (
    "SELECT raw_value, context, new_entity FROM work.write_history_key WHERE batch_id = %s"
)
OLD_KEYS_SQL = (
    "SELECT DISTINCT ON (k.raw_value, k.context) k.raw_value, k.context, k.new_entity "
    "FROM work.write_history_key k JOIN work.write_batch b USING (batch_id) "
    "WHERE b.binding_id = %s AND b.kind = 'id_status' AND b.status = 'done' "
    "ORDER BY k.raw_value, k.context, k.batch_id DESC"
)
ATOMIC_SQL = (
    "SELECT rv.raw_value, ov.context, vm.state, vm.entity_id FROM work.raw_variant rv "
    "JOIN work.observed_value ov USING (value_id) "
    "JOIN work.value_mapping vm ON vm.value_id = ov.value_id AND vm.valid_to IS NULL "
    "WHERE rv.binding_id = %s"
)
CELLS_SQL = "SELECT raw_cell, split_status, part_value_ids FROM work.raw_cell WHERE binding_id = %s"
PARTS_SQL = (
    "SELECT ov.value_id, ov.context, vm.state, vm.entity_id FROM work.observed_value ov "
    "JOIN work.value_mapping vm ON vm.value_id = ov.value_id AND vm.valid_to IS NULL "
    "WHERE ov.binding_id = %s"
)
RESOLVE_SQL = "SELECT id, public_api.resolve(id) FROM unnest(%s::bigint[]) AS id"
ROWS_UPDATED_SQL = (
    "UPDATE work.write_history_key SET rows_updated = rows_updated + %s "
    "WHERE batch_id = %s AND raw_value = %s AND context = %s"
)
CHUNK_DONE_SQL = "UPDATE work.write_batch SET chunks_done = %s WHERE batch_id = %s"
SET_STATUS_SQL = "UPDATE work.write_batch SET status = %s WHERE batch_id = %s"
DONE_SQL = "UPDATE work.write_batch SET status = 'done', finished_at = now() WHERE batch_id = %s"
SIZE_SQL = (
    "SELECT pg_relation_size(c.oid) / current_setting('block_size')::int, c.relpages, c.reltuples "
    "FROM pg_class c WHERE c.oid = to_regclass(%s)"
)
DEAD_SQL = (
    "SELECT n_dead_tup, last_autovacuum > %s FROM pg_stat_user_tables WHERE relid = to_regclass(%s)"
)
CREATE_MAP_SQL = (
    "CREATE TEMP TABLE std_map (raw_value text, context jsonb, entity_id bigint, status text, "
    "entity_ids bigint[], statuses text[])"
)
COPY_MAP_SQL = (
    "COPY std_map (raw_value, context, entity_id, status, entity_ids, statuses) FROM STDIN"
)


class WritebackError(Exception):
    """A write-back that cannot go on. The message says how to fix it (J11)."""


class WaitingVacuum(Exception):
    """Mode D: autovacuum did not clean the table in time; the batch is `waiting_vacuum`."""


def connect_source(src: SourceDbSettings) -> psycopg.Connection[Any]:
    """The app user's autocommit connection to an input database."""
    return psycopg.connect(
        host=src.host,
        port=src.port,
        dbname=src.database,
        user=src.user,
        password=src.password.get_secret_value(),
        autocommit=True,
    )


# --------------------------------------------------------------------------- chunk planning


def plan_chunks(blocks: int, relpages: int, reltuples: float, n: int) -> tuple[int, int]:
    """(blocks per chunk, number of chunks) for chunks of about `n` rows over `blocks` pages: the
    blocks per chunk are `max(1, round(n * relpages / max(reltuples, 1)))` (the plan). A table
    never analyzed (no `reltuples`) is read as FALLBACK_ROWS_PER_BLOCK rows per page."""
    per_block = (
        relpages / reltuples if relpages > 0 and reltuples > 0 else 1 / FALLBACK_ROWS_PER_BLOCK
    )
    per_chunk = max(1, round(n * per_block))
    return per_chunk, -(-blocks // per_chunk)


def chunk_range(i: int, per_chunk: int, total: int, blocks: int) -> tuple[int, int]:
    """The block range `[b0, b1)` of chunk `i`; the last chunk reaches past the end, so pages that
    concurrent inserts added during the run are included."""
    last = i == total - 1
    return i * per_chunk, blocks + LAST_CHUNK_EXTRA_BLOCKS if last else (i + 1) * per_chunk


# --------------------------------------------------------------------------- the target mapping


def atomic_entity(state: str, entity: int | None, survivor: Mapping[int, int]) -> dict[str, Any]:
    """The value of one key: the ID only for `resolved` (D13), as its survivor if merged."""
    ident = survivor.get(entity, entity) if state == "resolved" and entity is not None else None
    return {"entity_id": ident, "status": STATUS_OF_STATE[state]}


def cell_entity(
    split: str, parts: Sequence[tuple[str, int | None]], survivor: Mapping[int, int]
) -> dict[str, Any]:
    """The value of one multi-value cell: one element per part in cell order (the ID NULL for a
    part that is not `resolved`); an unclear cell has no IDs and the status `needs_review`."""
    if split != "ok":
        return UNCLEAR
    one = [atomic_entity(state, entity, survivor) for state, entity in parts]
    return {"entity_ids": [p["entity_id"] for p in one], "statuses": [p["status"] for p in one]}


def key_of(raw: str, context: Mapping[str, Any]) -> tuple[str, str]:
    return raw, json.dumps(context, sort_keys=True)


def survivors(settings: Settings, entities: set[int]) -> dict[int, int]:
    """Entities that were merged away, to their survivor (`public_api.resolve`). stdref is opened
    only when the mapping has an entity."""
    if not entities:
        return {}
    with psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref:
        found = ref.execute(RESOLVE_SQL, [sorted(entities)]).fetchall()
    return {old: new for old, new in found if old != new and new is not None}


def target_mapping(
    settings: Settings, work: psycopg.Connection[Any], binding_id: int, multi: bool
) -> dict[tuple[str, str], tuple[str, dict[str, Any], dict[str, Any]]]:
    """`(raw value, canonical context)` -> `(raw value, context, new entity)` for every raw spelling
    (atomic) or raw cell (multi-value) of the binding, from the current mappings.
    ponytail: the whole mapping is held in memory; a multi-value cell gets the context of its first
    part, an unclear cell the empty context (it has no part to take it from)."""
    result: dict[tuple[str, str], tuple[str, dict[str, Any], dict[str, Any]]] = {}
    if not multi:
        found = work.execute(ATOMIC_SQL, [binding_id]).fetchall()
        merged = survivors(settings, {e for _, _, s, e in found if s == "resolved"})
        for raw, context, state, entity in found:
            result[key_of(raw, context)] = (raw, context, atomic_entity(state, entity, merged))
        return result
    parts = {
        vid: (ctx, state, entity)
        for vid, ctx, state, entity in work.execute(PARTS_SQL, [binding_id]).fetchall()
    }
    merged = survivors(settings, {e for _, s, e in parts.values() if s == "resolved"})
    for raw, split, value_ids in work.execute(CELLS_SQL, [binding_id]).fetchall():
        context = parts[value_ids[0]][0] if value_ids else {}
        entity = cell_entity(split, [(parts[v][1], parts[v][2]) for v in value_ids], merged)
        result[key_of(raw, context)] = (raw, context, entity)
    return result


# --------------------------------------------------------------------------- the UPDATE


def context_expression(case: Case) -> sql.Composable:
    """The context of the row `t` as the JSON the mapping is keyed by: one `(expr)::text` per key,
    over the row `s` (the same row, found again by `ctid`) and the binding's join.
    ponytail: the expressions come from the owner-confirmed binding context, as in ddl.py."""
    context = case.row["context"] or {}
    columns = context.get("columns") or {}
    if not columns:
        return sql.SQL("'{}'::jsonb")
    pairs = sql.SQL(", ").join(
        sql.SQL("{k}, ({e})::text").format(k=sql.Literal(k), e=sql.SQL(e.replace("%", "%%")))
        for k, e in columns.items()
    )
    return sql.SQL(
        "(SELECT jsonb_build_object({pairs}) FROM {t} AS s {join} WHERE s.ctid = t.ctid)"
    ).format(
        pairs=pairs,
        t=table_name(case),
        join=sql.SQL((context.get("join") or "").replace("%", "%%")),
    )


def table_name(case: Case) -> sql.Composable:
    return pg_ident(case.row["schema_name"], case.row["table_name"])


def update_statement(case: Case) -> sql.Composed:
    """One chunk: update the rows of a block range whose columns differ from the mapping, and
    return how many rows each mapping key updated."""
    ids, status = pg_ident(case.id_column), pg_ident(case.status_column)
    new_id, new_status = ("entity_ids", "statuses") if case.multi else ("entity_id", "status")
    return sql.SQL(
        "WITH u AS (UPDATE {t} AS t SET {i} = m.{ni}, {s} = m.{ns} FROM pg_temp.std_map m "
        "WHERE t.ctid >= %s::tid AND t.ctid < %s::tid AND m.raw_value = t.{c}::text "
        "AND m.context = {ctx} AND (t.{i}, t.{s}) IS DISTINCT FROM (m.{ni}, m.{ns}) "
        "RETURNING m.raw_value AS rv, m.context AS cx) "
        "SELECT rv, cx, count(*) FROM u GROUP BY rv, cx"
    ).format(
        t=table_name(case),
        i=ids,
        s=status,
        ni=sql.Identifier(new_id),
        ns=sql.Identifier(new_status),
        c=pg_ident(case.row["column_name"]),
        ctx=context_expression(case),
    )


# --------------------------------------------------------------------------- between chunks


def wait_for_autovacuum(
    src: psycopg.Connection[Any], table: str, n: int, after: Any, cap_s: float
) -> bool:
    """Mode D (#119): poll `pg_stat_user_tables` until fewer than `n` dead tuples remain or an
    autovacuum finished after `after`; False when `cap_s` seconds pass first.
    ponytail: `pg_stat_force_next_flush` needs PostgreSQL 15 or later."""
    deadline = time.monotonic() + cap_s
    while True:
        src.execute("SELECT pg_stat_force_next_flush()")
        dead, vacuumed = src.execute(DEAD_SQL, [after, table]).fetchone() or (0, False)
        if dead < n or vacuumed:
            return True
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(POLL_S, left))


# --------------------------------------------------------------------------- the command


def record_batch(
    work: psycopg.Connection[Any],
    binding_id: int,
    n: int,
    plan: dict[str, Any],
    mapping: Mapping[Any, tuple[str, dict[str, Any], dict[str, Any]]],
    old: Mapping[Any, dict[str, Any]],
) -> int:
    """The event, the batch and the history keys of a new batch, in one transaction and before any
    write to the source. `old` holds the previous value of a key (by `key_of`); `plan` goes into
    the event and its `total` is the batch's chunk count. Shared with ClickHouse (`ch.py`)."""
    counts: dict[str, int] = {}
    for _, _, entity in mapping.values():
        for s in entity.get("statuses") or [entity.get("status")]:
            counts[s] = counts.get(s, 0) + 1
    with work.transaction():
        event_id = events.record(
            work,
            SYSTEM,
            "writeback.apply",
            "binding",
            str(binding_id),
            payload={"binding": binding_id, "chunk_rows": n, "keys": len(mapping), "counts": counts}
            | plan,
        )
        [(batch_id,)] = work.execute(
            INSERT_BATCH_SQL, [binding_id, event_id, n, plan.get("total")]
        ).fetchall()
        with work.cursor() as cur, cur.copy(COPY_KEYS_SQL) as copy:
            for key, (raw, context, entity) in mapping.items():
                before = old.get(key)
                copy.write_row(
                    (
                        batch_id,
                        raw,
                        Jsonb(context),
                        Jsonb(before) if before else None,
                        Jsonb(entity),
                    )
                )
    return int(batch_id)


def start_batch(
    settings: Settings,
    work: psycopg.Connection[Any],
    case: Case,
    n: int,
    size: tuple[int, int, float],
) -> tuple[int, int, int, dict[str, Any]]:
    """A new batch: build the target mapping, record the event and the batch, and store the keys
    (with their previous value) before any UPDATE. Returns (batch, chunk rows, chunks done,
    chunk plan)."""
    binding_id = case.row["binding_id"]
    blocks, relpages, reltuples = size
    mapping = target_mapping(settings, work, binding_id, case.multi)
    per_chunk, total = plan_chunks(blocks, relpages, reltuples, n)
    total = total if mapping else 0
    old = {key_of(r, c): e for r, c, e in work.execute(OLD_KEYS_SQL, [binding_id]).fetchall()}
    plan = {"blocks": blocks, "per_chunk": per_chunk, "total": total}
    return record_batch(work, binding_id, n, plan, mapping, old), n, 0, plan


def load_map(work: psycopg.Connection[Any], src: psycopg.Connection[Any], batch_id: int) -> None:
    """The mapping of the batch (from its history keys) into `std_map` of the source session."""
    src.execute(CREATE_MAP_SQL)
    with src.cursor() as cur, cur.copy(COPY_MAP_SQL) as copy:
        for raw, context, entity in work.execute(BATCH_KEYS_SQL, [batch_id]).fetchall():
            copy.write_row(
                (
                    raw,
                    Jsonb(context),
                    entity.get("entity_id"),
                    entity.get("status"),
                    entity.get("entity_ids"),
                    entity.get("statuses"),
                )
            )
    src.execute("ANALYZE std_map")


def write_back(settings: Settings, case: Case, chunk_rows: int) -> str:
    """`std writeback apply` for a PostgreSQL binding whose columns exist (steps 3 to 8 of
    P1-S09). An open batch of the binding is resumed from `chunks_done`; otherwise a new one
    starts. Raises `WaitingVacuum` (exit 4) when mode D times out.
    ponytail: a failure other than that leaves the batch `running`; the next apply resumes it, so
    `failed` is never written. `rows_updated` can undercount after a crash between the source
    commit and the stdwork commit of one chunk (the re-run chunk updates nothing)."""
    binding_id = case.row["binding_id"]
    table = table_name(case)
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work,
        connect_source(case.src) as src,
    ):
        if not work.execute(LOCK_SQL, [LOCK_CLASS, binding_id]).fetchone()[0]:  # type: ignore[index]
            raise WritebackError(
                f"another `std writeback apply` is running for binding {binding_id}. "
                "Fix: wait for it, then run apply again"
            )
        name = table.as_string(src)
        if case.mode == "W":  # the app owns the table; mode D leaves ANALYZE to the DBA
            src.execute(sql.SQL("ANALYZE {t}").format(t=table))
        open_batch = work.execute(OPEN_BATCH_SQL, [binding_id]).fetchone()
        if open_batch:
            batch_id, n, total, done, plan = open_batch
            blocks, per_chunk = plan["blocks"], plan["per_chunk"]
        else:
            [size] = src.execute(SIZE_SQL, [name]).fetchall()
            batch_id, n, done, plan = start_batch(settings, work, case, chunk_rows, size)
            blocks, per_chunk, total = plan["blocks"], plan["per_chunk"], plan["total"]
        work.execute(SET_STATUS_SQL, ["running", batch_id])
        updated = 0
        if done < total:
            load_map(work, src, batch_id)
            statement = update_statement(case)
            crash_after = os.environ.get(CRASH_ENV)
            cap_s = float(os.environ.get(WAIT_ENV, WAIT_DEFAULT_S))
            for i in range(done, total):
                b0, b1 = chunk_range(i, per_chunk, total, blocks)
                with src.transaction():
                    counted = src.execute(statement, [f"({b0},0)", f"({b1},0)"]).fetchall()
                committed = src.execute("SELECT clock_timestamp()").fetchone()[0]  # type: ignore[index]
                with work.transaction():
                    for raw, context, count in counted:
                        work.execute(ROWS_UPDATED_SQL, [count, batch_id, raw, Jsonb(context)])
                    work.execute(CHUNK_DONE_SQL, [i + 1, batch_id])
                updated += sum(c for _, _, c in counted)
                if crash_after == str(i + 1):
                    os._exit(EXIT_CRASH)
                if i + 1 == total:
                    break
                if case.mode == "W":
                    src.execute(sql.SQL("VACUUM {t}").format(t=table))
                elif not wait_for_autovacuum(src, name, n, committed, cap_s):
                    work.execute(SET_STATUS_SQL, ["waiting_vacuum", batch_id])
                    raise WaitingVacuum(
                        f"autovacuum has not cleaned {name}; DBA can lower its autovacuum "
                        "thresholds (see plan output) — re-run apply to resume"
                    )
        work.execute(DONE_SQL, [batch_id])
    return (
        f"binding {binding_id}: batch {batch_id} done, {total} chunks, "
        f"{updated} rows updated in this run"
    )
