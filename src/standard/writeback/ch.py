"""ClickHouse map refresh (20-phase-1.md P1-S12; design.md D14, #40, #117, #126).

`refresh` writes the target mapping of a binding into `std.map_<b>` without touching the source
table: it fills the helper table `std.map_<b>_new` (the same `CREATE TABLE` as the plan), swaps the
two with `EXCHANGE TABLES`, reloads `std.dict_<b>` and the chained context dictionaries, and checks
`system.dictionaries`. A failed reload swaps the old map back. The mapping itself and the batch and
history rows are those of the PostgreSQL write-back (`pg.py`): the history keys are stored before
the first insert.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import psycopg
import pyarrow as pa
from clickhouse_connect.driver.exceptions import ClickHouseError

from standard.bindings.actions import ch_connect
from standard.db.ident import ch_ident
from standard.writeback import ddl, pg

if TYPE_CHECKING:
    from standard.config import Settings

BLOCK_ROWS = 100_000  # rows per Arrow insert (the plan)
AMBIGUOUS = {"entity_id": None, "status": "ambiguous"}
AMBIGUOUS_CELL = {"entity_ids": [], "statuses": ["ambiguous"]}
DICT_SQL = (
    "SELECT status, element_count, last_exception FROM system.dictionaries "
    "WHERE database = 'std' AND name = {n:String}"
)
READ_SQL = "SELECT * FROM std.{t:Identifier}"
STALE_SQL = (
    "UPDATE work.write_batch SET status = 'failed' "
    "WHERE binding_id = %s AND kind = 'id_status' AND status = 'running'"
)

Key = tuple[str, ...]  # (raw value, then one text per context key of the map)


def std_name(name: str) -> str:
    return f"std.{ch_ident(name)}"


def reload_statement(name: str) -> str:
    return f"SYSTEM RELOAD DICTIONARY {std_name(name)}"


def drop_new_statement(b: int) -> str:
    return f"DROP TABLE IF EXISTS {std_name(f'map_{b}_new')}"


def exchange_statement(b: int) -> str:
    return f"EXCHANGE TABLES {std_name(f'map_{b}')} AND {std_name(f'map_{b}_new')}"


def map_key(raw: str, context: Mapping[str, Any] | None, keys: list[str]) -> Key:
    """The key of a map row: NULL in a context key is `''` (the ALIAS reads `ifNull(..., '')`)."""
    found = context or {}
    return (raw, *("" if found.get(k) is None else str(found[k]) for k in keys))


def collapse(
    mapping: Mapping[Any, tuple[str, dict[str, Any], dict[str, Any]]], keys: list[str], cells: bool
) -> dict[Key, dict[str, Any]]:
    """The map rows: one per map key. Two stdwork keys that differ only in a context key the map
    does not have (a dropped ALIAS context, #126) fall together: the same result stays, different
    results become `ambiguous`."""
    groups: dict[Key, list[dict[str, Any]]] = {}
    for raw, context, entity in mapping.values():
        groups.setdefault(map_key(raw, context, keys), []).append(entity)
    unclear = AMBIGUOUS_CELL if cells else AMBIGUOUS
    return {
        key: found[0] if all(e == found[0] for e in found) else unclear
        for key, found in groups.items()
    }


def arrow_block(keys: list[str], items: list[tuple[Key, dict[str, Any]]], cells: bool) -> pa.Table:
    """The Arrow table of one insert: no ID is `0` (`entity_id UInt64`), a cell has the arrays."""
    columns = list(zip(*(k for k, _ in items), strict=True))
    entities = [e for _, e in items]
    ids = [(0 if cells else e["entity_id"] or 0) for e in entities]
    list_ids = [[i or 0 for i in e["entity_ids"]] if cells else [] for e in entities]
    return pa.table(
        {
            **{
                name: pa.array(columns[i], pa.string())
                for i, name in enumerate(["raw_value", *keys])
            },
            "entity_id": pa.array(ids, pa.uint64()),
            "status": pa.array(["" if cells else e["status"] for e in entities], pa.string()),
            "entity_ids": pa.array(list_ids, pa.list_(pa.uint64())),
            "statuses": pa.array(
                [e["statuses"] if cells else [] for e in entities], pa.list_(pa.string())
            ),
        }
    )


def read_map(client: Any, b: int, keys: list[str], cells: bool) -> dict[Key, dict[str, Any]]:
    """The content of `std.map_<b>` in the shape of the history keys (step 2: the old content).
    ponytail: the whole map is held in memory, as the target mapping is."""
    found = client.query(READ_SQL, parameters={"t": f"map_{b}"}).result_rows  # DDL column order
    n = len(keys) + 1
    return {
        tuple(row[:n]): (
            {"entity_ids": [i or None for i in row[n + 2]], "statuses": list(row[n + 3])}
            if cells
            else {"entity_id": row[n] or None, "status": row[n + 1]}
        )
        for row in found
    }


def reload(client: Any, name: str) -> str:
    """`SYSTEM RELOAD DICTIONARY std.<name>`: the error text, or `''`."""
    try:
        client.command(reload_statement(name))
    except ClickHouseError as exc:
        return str(exc)
    return ""


def dictionary_error(client: Any, name: str, rows: int | None) -> str:
    """Reload `std.<name>` and return what is wrong with it, or `''`. A failed reload raises on
    some ClickHouse versions and only sets `last_exception` on others, so both are read."""
    raised = reload(client, name)
    shown = client.query(DICT_SQL, parameters={"n": name}).result_rows
    if not shown:
        return raised or f"std.{name} is not visible in system.dictionaries"
    status, count, exception = shown[0]
    problems = [raised, exception]
    if not (raised or exception):
        if status != "LOADED":
            problems.append(f"status {status}")
        elif rows is not None and count != rows:
            problems.append(f"element_count {count}, the map has {rows} rows")
    return " | ".join(p for p in problems if p)


def require_dictionary(client: Any, b: int) -> None:
    if not client.query(DICT_SQL, parameters={"n": f"dict_{b}"}).result_rows:
        raise ddl.PlanError(
            f"dictionary std.dict_{b} does not exist or the app user cannot see it. Fix: run "
            f"`std writeback plan --binding {b}` and give the script to the DBA (mode D)"
        )


def rebuild_map(
    client: Any, case: ddl.Case, keys: list[str], cells: bool, entities: Mapping[Key, Any]
) -> None:
    """Fill `std.map_<b>_new` with `entities`, swap it in, reload the dictionaries and check them
    (apply steps 3 to 7, and the undo). A failed reload swaps the old map back and raises
    `pg.WritebackError` with the ClickHouse error."""
    b = case.row["binding_id"]
    swapped = False
    try:
        client.command(drop_new_statement(b))
        client.command(ddl.map_table_statement(b, keys, "_new"))
        items = list(entities.items())
        for i in range(0, len(items), BLOCK_ROWS):
            block = arrow_block(keys, items[i : i + BLOCK_ROWS], cells)
            client.insert_arrow(f"map_{b}_new", block, database="std")
        client.command(exchange_statement(b))
        swapped = True
        wrong = dictionary_error(client, f"dict_{b}", len(items))
        for d in (case.row["context"] or {}).get("ch_context_dicts", []):
            wrong = wrong or dictionary_error(client, f"ctx_{b}_{d['name']}", None)
        if wrong:
            raise pg.WritebackError(
                f"the dictionary of binding {b} did not load: {wrong}. The previous map "
                f"is back. Fix: the DBA checks that {ddl.DICT_USER} can read std.map_{b} "
                f"(`std writeback plan --binding {b}`), then run the command again"
            )
    except Exception:
        if swapped:
            client.command(exchange_statement(b))
            reload(client, f"dict_{b}")  # serve the previous map again; may fail too
        client.command(drop_new_statement(b))
        raise
    client.command(drop_new_statement(b))


def refresh(settings: Settings, case: ddl.Case, trigger: int | None = None) -> str:
    """`std writeback apply` for a ClickHouse binding whose ALIAS columns exist (steps 1 to 7).
    Raises `pg.WritebackError` with the ClickHouse error when a dictionary does not load; the
    previous map is back and the batch is `failed`.
    ponytail: a crash between the swap and the end leaves `map_<b>_new` (the next apply drops it)
    and a `running` batch (the next apply marks it `failed`)."""
    b = case.row["binding_id"]
    cells = case.multi and case.row["value_format"] != "native_array"
    client = ch_connect(case.src)
    try:
        keys = ddl.ch_context(case, client)[0]
        require_dictionary(client, b)
        with psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work:
            if not work.execute(pg.LOCK_SQL, [pg.LOCK_CLASS, b]).fetchone()[0]:  # type: ignore[index]
                raise pg.WritebackError(
                    f"another `std writeback apply` is running for binding {b}. "
                    "Fix: wait for it, then run apply again"
                )
            work.execute(STALE_SQL, [b])
            mapping = pg.target_mapping(settings, work, b, cells)
            entities = collapse(mapping, keys, cells)
            before = read_map(client, b, keys, cells)
            old = {
                k: before[map_key(raw, ctx, keys)]
                for k, (raw, ctx, _) in mapping.items()
                if map_key(raw, ctx, keys) in before
            }
            batch_id = pg.record_batch(work, b, BLOCK_ROWS, {}, mapping, old, trigger=trigger)
            try:
                rebuild_map(client, case, keys, cells, entities)
            except Exception:
                work.execute(pg.SET_STATUS_SQL, ["failed", batch_id])
                raise
            work.execute(pg.DONE_SQL, [batch_id])
    finally:
        client.close()
    return (
        f"binding {b}: batch {batch_id} done, map std.map_{b} swapped in with "
        f"{len(entities)} rows, dictionaries reloaded, source table untouched"
    )
