"""`std writeback undo` (20-phase-1.md P1-S10; design.md D14, D17, #31, #128).

The undo puts back what one `done` batch wrote, from its history, and never deletes a history row.
PostgreSQL: the same chunked loop as apply (`pg.plan_chunks`, `pg.chunk_range`), over the keys of
the batch (`write_history_key`) and, for an in-place batch, its rows (`write_history`). A row is
put back only where it still holds what the batch wrote; any other row is left alone and counted as
skipped. ClickHouse: the map is rebuilt from the `old_entity` values and swapped in (`ch.py`).
The event and the undo batch are recorded at the end, in one transaction, because the event holds
the skipped count.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from standard import events
from standard.bindings.actions import ch_connect
from standard.bindings.confirm import typed
from standard.db.ident import pg_ident
from standard.vocab import require_owner
from standard.writeback import ch, ddl, pg

if TYPE_CHECKING:
    from collections.abc import Sequence

    from standard.config import Settings

BATCH_SQL = (
    "SELECT kind, status, chunk_rows FROM work.write_batch WHERE batch_id = %s AND binding_id = %s"
)
NEWER_SQL = (
    "SELECT batch_id FROM work.write_batch WHERE binding_id = %s AND batch_id > %s "
    "AND kind IN ('id_status', 'in_place') AND status = 'done' ORDER BY batch_id LIMIT 1"
)
# an older batch undone while this one was `done`: it skipped rows this one changed
UNDONE_BEFORE_SQL = (
    "SELECT a.batch_id FROM work.write_batch a "
    "JOIN work.decision_event e ON e.action = 'writeback.undo' "
    "AND e.payload->>'undone_batch' = a.batch_id::text "
    "JOIN work.write_batch u ON u.event_id = e.event_id AND u.kind = 'undo' "
    "WHERE a.binding_id = %s AND a.batch_id < %s AND a.kind IN ('id_status', 'in_place') "
    "AND a.status = 'undone' AND u.batch_id > %s ORDER BY a.batch_id LIMIT 1"
)
OLD_AND_NEW_SQL = (
    "SELECT raw_value, context, old_entity, new_entity FROM work.write_history_key "
    "WHERE batch_id = %s"
)
ROWS_SQL = "SELECT row_key, old_value, new_value FROM work.write_history WHERE batch_id = %s"
CREATE_UNDO_SQL = (
    "CREATE TEMP TABLE std_undo (raw_value text, context jsonb, new_id bigint, new_status text, "
    "new_ids bigint[], new_statuses text[], old_id bigint, old_status text, old_ids bigint[], "
    "old_statuses text[])"
)
COPY_UNDO_SQL = (
    "COPY std_undo (raw_value, context, new_id, new_status, new_ids, new_statuses, old_id, "
    "old_status, old_ids, old_statuses) FROM STDIN"
)
CREATE_ROWS_SQL = "CREATE TEMP TABLE std_rows (row_key jsonb, old_value text, new_value text)"
COPY_ROWS_SQL = "COPY std_rows (row_key, old_value, new_value) FROM STDIN"
UNDO_BATCH_SQL = (
    "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, chunks_total, "
    "chunks_done, status, finished_at) VALUES (%s, 'undo', %s, %s, %s, %s, 'done', now())"
)
UNDONE_SQL = "UPDATE work.write_batch SET status = 'undone' WHERE batch_id = %s AND status = 'done'"
IN_PLACE = "in_place"


def row_key_join(case: ddl.Case, key_shapes: Sequence[Sequence[str]]) -> sql.Composed:
    """`h.row_key` equals the row key expression of the shape it was recorded with. A batch whose
    row key changed between its chunks holds several key shapes in its history (RT-9, RT-14), and
    a jsonb object equals only the expression built over its own key columns, so this OR-group
    over the shapes of the batch joins every history row under the key shape of its own chunk."""
    group = sql.SQL(" OR ").join(
        sql.SQL("{k} = h.row_key").format(k=pg.row_key_expression(case, list(names)))
        for names in key_shapes
    )
    return sql.SQL("({group})").format(group=group)  # one parenthesized group (AND binds tighter)


def keys_statement(
    case: ddl.Case, key_shapes: Sequence[Sequence[str]] | None = None
) -> sql.Composed:
    """One chunk, by key: the rows of a block range whose ID and status still equal what the batch
    wrote go back to the old value (NULL if the key had none). Returns (rows put back, rows of a
    key of the batch that hold neither the new nor the old value: changed since, skipped).
    In place (`key_shapes` set, the key shapes of the batch's history) a row of the history is
    left to `rows_statement`: its written name can be a spelling of a key of the batch, and a row
    put back by both statements in one chunk moves to another block range, where a later chunk
    would not see it (RT-10)."""
    not_history = (
        sql.SQL(
            " AND NOT EXISTS (SELECT 1 FROM pg_temp.std_rows h "
            "WHERE {join} AND h.new_value = t.{c}::text)"
        ).format(join=row_key_join(case, key_shapes), c=pg_ident(case.row["column_name"]))
        if key_shapes
        else sql.SQL("")
    )
    ids, status = pg_ident(case.id_column), pg_ident(case.status_column)
    new_i, new_s, old_i, old_s = (
        sql.Identifier(n)
        for n in (
            ("new_ids", "new_statuses", "old_ids", "old_statuses")
            if case.multi
            else ("new_id", "new_status", "old_id", "old_status")
        )
    )
    return sql.SQL(
        "WITH hit AS (SELECT t.ctid AS tid, m.{old_i} AS oi, m.{old_s} AS os, "
        "t.{i} AS ci, t.{s} AS cs, "
        "(t.{i}, t.{s}) IS NOT DISTINCT FROM (m.{new_i}, m.{new_s}) AS same "
        "FROM {t} AS t JOIN pg_temp.std_undo m "
        "ON m.raw_value = t.{c}::text AND m.context = {ctx} "
        "WHERE t.ctid >= %s::tid AND t.ctid < %s::tid{not_history}), "
        "u AS (UPDATE {t} AS t SET {i} = hit.oi, {s} = hit.os FROM hit "
        "WHERE t.ctid = hit.tid AND hit.same AND (t.{i}, t.{s}) IS DISTINCT FROM (hit.oi, hit.os) "
        "RETURNING 1) "
        "SELECT (SELECT count(*) FROM u), "
        "(SELECT count(*) FROM hit WHERE NOT same AND (ci, cs) IS DISTINCT FROM (oi, os))"
    ).format(
        i=ids,
        s=status,
        c=pg_ident(case.row["column_name"]),
        t=pg.table_name(case),
        ctx=pg.context_expression(case),
        not_history=not_history,
        new_i=new_i,
        new_s=new_s,
        old_i=old_i,
        old_s=old_s,
    )


def rows_statement(
    case: ddl.Case, key_shapes: Sequence[Sequence[str]] | None = None
) -> sql.Composed:
    """One chunk, by row (in place): a row of the history whose bound column still holds the value
    the batch wrote gets its old value back, and its ID and status the old value of the key it had
    (NULL if none), each history row joined under the key shape of its own chunk (`key_shapes`:
    the shapes of the batch's history, or the binding's current key as the default). Returns the
    number of rows put back."""
    col = pg_ident(case.row["column_name"])
    return sql.SQL(
        "WITH hist AS (SELECT t.ctid AS tid, h.old_value AS ov, h.new_value AS nv, {ctx} AS cx "
        "FROM {t} AS t JOIN pg_temp.std_rows h ON {join} AND t.{c}::text = h.new_value "
        "WHERE t.ctid >= %s::tid AND t.ctid < %s::tid), "
        "u AS (UPDATE {t} AS t SET {c} = hist.ov, {i} = m.old_id, {s} = m.old_status "
        "FROM hist LEFT JOIN pg_temp.std_undo m ON m.raw_value = hist.ov AND m.context = hist.cx "
        "WHERE t.ctid = hist.tid AND t.{c}::text = hist.nv RETURNING 1) "
        "SELECT count(*) FROM u"
    ).format(
        ctx=pg.context_expression(case),
        t=pg.table_name(case),
        join=row_key_join(case, key_shapes if key_shapes else [case.row["row_key"]]),
        c=col,
        i=pg_ident(case.id_column),
        s=pg_ident(case.status_column),
    )


def held_statement(
    case: ddl.Case, key_shapes: Sequence[Sequence[str]], value: str
) -> sql.Composed:
    """The rows of the history that hold `value` (`old_value`: put back by an interrupted undo, or
    never written, so not skipped; `new_value`: not put back). Counted once before the first chunk
    and once after the last, because a chunk moves the rows it puts back into other block ranges.
    Each history row is joined under the key shape of its own chunk (RT-14)."""
    return sql.SQL(
        "SELECT count(*) FROM {t} AS t JOIN pg_temp.std_rows h "
        "ON {join} AND t.{c}::text = h.{v}"
    ).format(
        t=pg.table_name(case),
        join=row_key_join(case, key_shapes),
        c=pg_ident(case.row["column_name"]),
        v=sql.Identifier(value),
    )


def load_undo(
    work: psycopg.Connection[Any], src: psycopg.Connection[Any], batch_id: int
) -> tuple[int, list[list[str]]]:
    """The keys of the batch (old and new value) into `std_undo`, and for an in-place batch its
    rows into `std_rows`, in the source session. Returns the number of history rows and the key
    shapes the batch was written with: the key columns of every shape present in its history, in
    first-seen order (the binding's `row_key` may have changed since the apply, RT-9, even
    between two chunks of the batch, RT-14 — the history rows are append-only, D35, so each shape
    is carried, never rewritten).
    ponytail: the whole history of the batch is held in the source session, as apply holds the
    mapping."""
    src.execute(CREATE_UNDO_SQL)
    with src.cursor() as cur, cur.copy(COPY_UNDO_SQL) as copy:
        for raw, context, old, new in work.execute(OLD_AND_NEW_SQL, [batch_id]).fetchall():
            old = old or {}
            copy.write_row(
                (
                    raw,
                    Jsonb(context),
                    new.get("entity_id"),
                    new.get("status"),
                    new.get("entity_ids"),
                    new.get("statuses"),
                    old.get("entity_id"),
                    old.get("status"),
                    old.get("entity_ids"),
                    old.get("statuses"),
                )
            )
    src.execute("ANALYZE std_undo")
    src.execute(CREATE_ROWS_SQL)
    n, shapes = 0, []
    with src.cursor() as cur, cur.copy(COPY_ROWS_SQL) as copy:
        for key, old_value, new_value in work.execute(ROWS_SQL, [batch_id]).fetchall():
            copy.write_row((Jsonb(key), old_value, new_value))
            n += 1
            names = list(key)
            if names not in shapes:  # the shape this row's chunk was written with (RT-14)
                shapes.append(names)
    src.execute("ANALYZE std_rows")
    return n, shapes


def undo_pg(
    work: psycopg.Connection[Any], case: ddl.Case, batch_id: int, in_place: bool, n: int
) -> tuple[int, int, int]:
    """The chunked undo of a PostgreSQL batch: (chunks, rows put back, rows skipped).
    ponytail: a mode D timeout (autovacuum) stops the undo half done; run it again to finish, the
    rows put back by the first run are not counted again and are not counted as skipped."""
    binding_id = case.row["binding_id"]
    table = pg.table_name(case)
    with pg.connect_source(case.src) as src:
        name = table.as_string(src)
        if case.mode == "W":  # the app owns the table; mode D leaves ANALYZE to the DBA
            src.execute(sql.SQL("ANALYZE {t}").format(t=table))
        [(blocks, relpages, reltuples)] = src.execute(pg.SIZE_SQL, [name]).fetchall()
        per_chunk, total = pg.plan_chunks(blocks, relpages, reltuples, n)
        history_rows, key_shapes = load_undo(work, src, batch_id)
        in_place = in_place and history_rows > 0
        keys = keys_statement(case, key_shapes if in_place else None)
        rows = rows_statement(case, key_shapes) if in_place else None
        restored = skipped = restored_rows = held_old = 0
        if rows is not None:
            [(held_old,)] = src.execute(held_statement(case, key_shapes, "old_value")).fetchall()
        for i in range(total):
            b0, b1 = pg.chunk_range(i, per_chunk, total, blocks)
            with src.transaction():
                done, left = src.execute(keys, [f"({b0},0)", f"({b1},0)"]).fetchone() or (0, 0)
                restored, skipped = restored + done, skipped + left
                if rows is not None:
                    [(count,)] = src.execute(rows, [f"({b0},0)", f"({b1},0)"]).fetchall()
                    restored_rows += count
            committed = src.execute("SELECT clock_timestamp()").fetchone()[0]  # type: ignore[index]
            if i + 1 < total and not pg.between_chunks(case, src, name, n, committed):
                raise pg.WritebackError(
                    f"autovacuum has not cleaned {name}, the undo stopped after chunk {i + 1} of "
                    f"{total}. Fix: the DBA can lower its autovacuum thresholds (see `std "
                    f"writeback plan --binding {binding_id}`), then run the undo again"
                )
        if rows is not None:  # a row still holding the written name was missed, not skipped
            [(left,)] = src.execute(held_statement(case, key_shapes, "new_value")).fetchall()
            if left:
                raise pg.WritebackError(
                    f"the undo of batch {batch_id} left {left} rows holding the name the batch "
                    f"wrote, so the batch stays done. Fix: run the undo again (binding "
                    f"{binding_id}); if it repeats, correct those rows by hand"
                )
    skipped += history_rows - restored_rows - held_old  # held_old: put back before, not skipped
    if restored + restored_rows == 0 and skipped:  # a batch that restored nothing is not undone
        raise pg.WritebackError(
            f"the undo of batch {batch_id} put back no row and skipped {skipped}, so the batch "
            "stays done. Fix: the rows no longer hold what the batch wrote (changed since, or by "
            f"a newer batch); undo the newer batch first (work.write_batch, binding {binding_id})"
        )
    return total, restored + restored_rows, skipped


def undo_ch(work: psycopg.Connection[Any], case: ddl.Case, batch_id: int) -> int:
    """The ClickHouse undo: the map as it was before the batch. Returns the rows of the new map.
    ponytail: only the keys of the batch come back; a key the earlier map had and the batch's
    mapping lacked was dropped by the apply and stays dropped."""
    b = case.row["binding_id"]
    cells = case.multi and case.row["value_format"] != "native_array"
    client = ch_connect(case.src)
    try:
        keys = ddl.ch_context(case, client)[0]
        ch.require_dictionary(client, b)
        old = {
            pg.key_of(raw, ctx): (raw, ctx, entity)
            for raw, ctx, entity, _ in work.execute(OLD_AND_NEW_SQL, [batch_id]).fetchall()
            if entity
        }
        entities = ch.collapse(old, keys, cells)
        ch.rebuild_map(client, case, keys, cells, entities)
    finally:
        client.close()
    return len(entities)


def undo(
    settings: Settings, binding_id: int, batch_id: int, actor: str | None, actor_type: str | None
) -> str:
    """`std writeback undo` (owner-only, because it changes source data): put back what the `done`
    batch wrote, then record the undo batch and the event `writeback.undo`."""
    require_owner(actor_type)
    if not actor:
        raise pg.WritebackError("std writeback undo needs --actor NAME. Fix: pass your name")
    case = ddl.load(settings, binding_id)
    with psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work:
        # one lock for both databases, held until `work` closes: apply holds the same one (RT-5)
        if not work.execute(pg.LOCK_SQL, [pg.LOCK_CLASS, binding_id]).fetchone()[0]:  # type: ignore[index]
            raise pg.WritebackError(
                f"another `std writeback` command is running for binding {binding_id}. "
                "Fix: wait for it, then run undo again"
            )
        found = work.execute(BATCH_SQL, [batch_id, binding_id]).fetchone()
        if found is None or found[0] not in ("id_status", IN_PLACE) or found[1] != "done":
            state = "does not exist" if found is None else f"is {found[0]} / {found[1]}"
            raise pg.WritebackError(
                f"batch {batch_id} of binding {binding_id} {state}, so it cannot be undone. "
                "Fix: only a batch of status done that wrote the ID and status columns can be "
                f"undone; see work.write_batch for binding {binding_id}"
            )
        kind, _, n = found
        is_pg = case.row["db_kind"] == "postgres"
        newer = None if is_pg else work.execute(NEWER_SQL, [binding_id, batch_id]).fetchone()
        if newer:  # the map is rebuilt from this batch alone, so a newer batch would be lost
            raise pg.WritebackError(
                f"batch {newer[0]} of binding {binding_id} is newer than batch {batch_id}. "
                f"Fix: undo batch {newer[0]} first (a ClickHouse undo restores the whole map)"
            )
        older = work.execute(UNDONE_BEFORE_SQL, [binding_id, batch_id, batch_id]).fetchone()
        if older:  # that undo skipped the rows this batch changed; their old value is stale
            raise pg.WritebackError(
                f"batch {older[0]} of binding {binding_id} was undone while batch {batch_id} was "
                f"done, so batch {batch_id} holds old values that batch {older[0]} already "
                f"replaced. Fix: batch {batch_id} cannot be undone now; correct the rows by hand "
                "or apply a new mapping with `std writeback apply`"
            )
        typed(f"confirm undo {binding_id} {batch_id}")
        if is_pg:
            total, restored, skipped = undo_pg(work, case, batch_id, kind == IN_PLACE, n)
        else:
            restored, skipped, total = undo_ch(work, case, batch_id), 0, 0
        with work.transaction():
            event = events.record(
                work,
                events.Actor(actor, "human"),
                "writeback.undo",
                "binding",
                str(binding_id),
                payload={
                    "binding": binding_id,
                    "undone_batch": batch_id,
                    "rows_restored": restored,
                    "rows_skipped": skipped,
                },
            )
            work.execute(UNDO_BATCH_SQL, [binding_id, event, n, total, total])
            work.execute(UNDONE_SQL, [batch_id])
    what = "rows put back" if is_pg else "map rows restored"
    return (
        f"binding {binding_id}: batch {batch_id} undone, {restored} {what}, rows skipped: {skipped}"
    )
