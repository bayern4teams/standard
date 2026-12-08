"""Unit tests of `standard.values.stream` pinned against the surviving mutants of the P1-S02
mutation gate (evidence/P1-S02/SURVIVORS.md): the per-value failure markers of stdwork 0019
(owner decision #284) as `_load`/`_merge` write them, the `_storable`/`_escaped`/
`_context_json`/`context_hash` rules, the exact error and query texts, the named read-only
PostgreSQL cursor and the ClickHouse `readonly=1` setting.

Coverage work, not bug fixing: every test must pass against the current `src/`. `ingest` is the
unit under test wherever a marker lands in a real column — a wrong status crashes on 0019's
CHECK, a wrong NULL hits the NOT NULL of 0004 — so the pins are the table's own constraints
plus the exact rows. Real containers through the locked fixtures, no mocks (03 §3-§4).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import clickhouse_connect
import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from support.containers import ChServer, PgServer, WorkDb

from standard.values.stream import (
    Binding,
    _context_failed,
    _context_json,
    _escaped,
    _pg_rows,
    _storable,
    ch_query,
    context_hash,
    ingest,
    pg_query,
    stream_binding,
)

NUL_CTX = {"country": "D\x00E"}  # the RT-2 NUL context
NUL_VALUE = "Ru\x00st"  # the RT-2 NUL value
BAD_NUL_CELL = r'["a\u0000b"]'  # RT-1: the source cell, plain ASCII, its part holds a NUL
BAD_SUR_CELL = r'["\ud800"]'  # RT-1: the source cell, its part is a lone surrogate

# --------------------------------------------------------------------------- storable and escaped


def test_storable_rules() -> None:
    assert _storable("")
    assert _storable("Köln")
    assert _storable("plain")
    assert not _storable("\x00")
    assert not _storable("a\x00b")
    assert not _storable("\x00tail")
    assert not _storable("head\x00")
    assert not _storable("\ud800")
    assert not _storable("x\ud800y")


def test_escaped_is_the_json_spelling() -> None:
    assert _escaped(NUL_VALUE) == '"Ru\\u0000st"'
    assert _escaped("\ud800") == '"\\ud800"'
    assert _escaped("plain") == '"plain"'


def test_context_json_stores_the_escape_of_an_unstorable_string() -> None:
    assert _context_json({}) == "{}"
    assert _context_json({"country": None}) == '{"country": null}'
    assert _context_json({"country": "de"}) == '{"country": "de"}'
    assert _context_json(NUL_CTX) == '{"country": "\\"D\\\\u0000E\\""}'
    # ensure_ascii=False: a storable non-ASCII string stays verbatim, not \\u escaped.
    assert (
        _context_json({"country": "D\x00E", "city": "Köln"})
        == '{"country": "\\"D\\\\u0000E\\"", "city": "Köln"}'
    )


def test_context_failed() -> None:
    assert not _context_failed({})
    assert not _context_failed({"country": None, "city": "de"})
    assert _context_failed(NUL_CTX)
    assert _context_failed({"country": "\ud800"})


# --------------------------------------------------------------------------- context_hash


def test_context_hash_of_a_surrogate_context_is_the_surrogatepass_digest() -> None:
    # The exact digests of the UTF-8 (surrogatepass for the first) bytes of the canonical JSON,
    # computed outside the module: the RT-1 context still has ONE stable hash (#284).
    assert context_hash({"country": "\ud800"}) == (
        "fb67ea85db33228a7e1c0a00c26546e3db814a4d30aaaaa0e47586d8ab9507d8"
    )
    assert context_hash({"country": "D\x00E"}) == (
        "fee754003a78dbe402659f61bc55c2c6d2678180b406f07b67819697ce43bab2"
    )
    assert context_hash({"country": "\ud800"}) == context_hash({"country": "\ud800"})
    assert context_hash({"country": "\ud800"}) != context_hash({"country": "\ud801"})
    assert context_hash({"country": "\ud800"}) != context_hash({"domain": "\ud800"})


# --------------------------------------------------------------------------- exact texts


def test_unknown_context_keys_are_all_named_with_the_allowed_list() -> None:
    b = Binding(7, "public", "t", "col", "atomic", None, {"columns": {"mars": "x", "planet": "y"}})
    expected = (
        "binding 7: unknown context key mars, planet. Fix: use only "
        "country, domain, lei, ror, admin1, city, full_address"
    )
    with pytest.raises(ValueError) as exc_pg:
        pg_query(b)
    assert str(exc_pg.value) == expected
    with pytest.raises(ValueError) as exc_ch:
        ch_query(b)
    assert str(exc_ch.value) == expected


def test_ch_query_carries_the_context_join() -> None:
    b = Binding(
        9,
        "sh",
        "tb",
        "v",
        "atomic",
        None,
        {"columns": {"country": "j.`cc`"}, "join": "LEFT JOIN x AS j ON j.id = s.id"},
    )
    assert ch_query(b) == (
        "SELECT toString(s.`v`) AS v, ifNull(toString(j.`cc`), '') AS `c_country`, "
        "count() AS n FROM `sh`.`tb` AS s LEFT JOIN x AS j ON j.id = s.id "
        "WHERE s.`v` IS NOT NULL GROUP BY 1, 2"
    )


# --------------------------------------------------------------------------- the stdwork rows


def new_binding(
    work_db: WorkDb,
    fmt: str,
    delim: str | None = None,
    context: dict[str, Any] | None = None,
    kind: str = "postgres",
    schema: str = "public",
) -> Binding:
    """A confirmed binding row and the Binding stream_binding would read back for it."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
            "subject_id) VALUES ('unit', 'system', 'binding.confirm', 'binding', 'unit') "
            "RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('u', %s, 'SRC_U_') "
            "ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind RETURNING db_id",
            [kind],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, value_format, delimiter, context, status, event_id) "
            "VALUES (%s, %s, 't', 'col', 'text', %s, %s, %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], schema, fmt, delim, json.dumps(context or {}), ev[0]],
        ).fetchone()
        assert row is not None
    return Binding(row[0], schema, "t", "col", fmt, delim, context or {})


def table(work_db: WorkDb, name: str, binding_id: int) -> list[dict[str, Any]]:
    query = sql.SQL("SELECT * FROM work.{} WHERE binding_id = %s")
    with psycopg.connect(work_db.admin_url(), row_factory=dict_row) as conn:
        return conn.execute(query.format(sql.Identifier(name)), [binding_id]).fetchall()


def run(work_db: WorkDb, b: Binding, rows: list[tuple[str, dict[str, Any], int]]) -> int:
    with psycopg.connect(work_db.app_url(), autocommit=True) as work:
        return ingest(work, b, rows)


def by_norm(work_db: WorkDb, bid: int) -> dict[str, dict[str, Any]]:
    return {r["norm_value"]: r for r in table(work_db, "observed_value", bid)}


def variants(work_db: WorkDb, bid: int) -> dict[str, tuple[str, int]]:
    return {
        r["raw_value"]: (r["save_status"], r["occurrences"])
        for r in table(work_db, "raw_variant", bid)
    }


def cells(work_db: WorkDb, bid: int) -> dict[str, tuple[str, list[int], int]]:
    return {
        r["raw_cell"]: (r["split_status"], r["part_value_ids"], r["occurrences"])
        for r in table(work_db, "raw_cell", bid)
    }


def test_atomic_run_marks_unstorable_values_and_writes_no_cells(work_db: WorkDb) -> None:
    """0019 value-level markers: every unstorable atomic cell keeps a placeholder
    `observed_value` (the escaped spelling) with a 'failed' `raw_variant`, the ok rows stay
    'ok', and an atomic run writes no `raw_cell` row at all."""
    b = new_binding(work_db, "atomic")

    n = run(work_db, b, [("Acme", {}, 3), ("plain", NUL_CTX, 2), (NUL_VALUE, {}, 4)])
    assert n == 3

    v = by_norm(work_db, b.binding_id)
    assert set(v) == {"acme", '"plain"', '"ru\\u0000st"'}
    assert v["acme"]["display_value"] == "Acme"
    assert (v["acme"]["occurrences"], v["acme"]["context"]) == (3, {})
    assert v['"plain"']["display_value"] == '"plain"'
    assert v['"plain"']["context"] == {"country": '"D\\u0000E"'}
    assert v['"plain"']["context_hash"] == context_hash(NUL_CTX)
    assert v['"ru\\u0000st"']["display_value"] == '"Ru\\u0000st"'
    assert v['"ru\\u0000st"']["occurrences"] == 4
    assert v['"ru\\u0000st"']["context"] == {}

    assert variants(work_db, b.binding_id) == {
        "Acme": ("ok", 3),
        '"plain"': ("failed", 2),
        '"Ru\\u0000st"': ("failed", 4),
    }
    assert cells(work_db, b.binding_id) == {}
    # every failed variant points at the placeholder value of its own escaped pair
    ids = {r["raw_value"]: r["value_id"] for r in table(work_db, "raw_variant", b.binding_id)}
    assert ids['"Ru\\u0000st"'] == v['"ru\\u0000st"']["value_id"]
    assert ids["Acme"] == v["acme"]["value_id"]


def test_atomic_surrogate_and_second_run_of_a_failed_value(work_db: WorkDb) -> None:
    """A lone-surrogate value takes the same placeholder path (0019); a second run without the
    NUL value zeroes its counts and keeps the markers (rows are never deleted)."""
    b = new_binding(work_db, "atomic")

    run(work_db, b, [("\ud800x", {}, 2), (NUL_VALUE, {}, 1)])
    run(work_db, b, [(NUL_VALUE, {}, 5)])

    assert variants(work_db, b.binding_id) == {
        '"\\ud800x"': ("failed", 0),
        '"Ru\\u0000st"': ("failed", 5),
    }
    v = by_norm(work_db, b.binding_id)
    assert set(v) == {'"\\ud800x"', '"ru\\u0000st"'}
    assert v['"ru\\u0000st"']["display_value"] == '"Ru\\u0000st"'
    assert v['"\\ud800x"']["occurrences"] == 0
    assert v['"ru\\u0000st"']["occurrences"] == 5


def test_mixed_json_array_batch_marks_every_cell_kind(work_db: WorkDb) -> None:
    """RT-1 as a unit: a whole-cell failure stores NO value and NO variant of its own, an
    unclear cell with a NUL context is poisoned to 'failed', a cell whose own text holds a NUL
    is keyed by its JSON spelling, and the run does not stop at the first unclear or failed
    cell."""
    b = new_binding(work_db, "json_array")

    n = run(
        work_db,
        b,
        [
            ('{"a":1}', NUL_CTX, 2),
            ('["good"]', {"country": "de"}, 1),
            (BAD_NUL_CELL, {"country": "de"}, 1),
            (BAD_SUR_CELL, {"country": "de"}, 1),
            ('["good","two"]', {"country": "de"}, 3),
            ('\x00["a"]', {}, 1),
        ],
    )
    assert n == 2  # only good and two

    v = by_norm(work_db, b.binding_id)
    assert set(v) == {"good", "two"}  # an unstorable cell leaves no decision unit
    assert v["good"]["context_hash"] == context_hash({"country": "de"})
    assert v["good"]["occurrences"] == 4
    assert v["two"]["occurrences"] == 3

    got = cells(work_db, b.binding_id)
    ids = {r["norm_value"]: r["value_id"] for r in table(work_db, "observed_value", b.binding_id)}
    assert got['{"a":1}'] == ("failed", [], 2)
    assert got['["good"]'] == ("ok", [ids["good"]], 1)
    assert got[BAD_NUL_CELL] == ("failed", [], 1)
    assert got[BAD_SUR_CELL] == ("failed", [], 1)
    assert got['["good","two"]'] == ("ok", [ids["good"], ids["two"]], 3)
    assert got['"\\u0000[\\"a\\"]"'] == ("unclear", [], 1)

    assert variants(work_db, b.binding_id) == {"good": ("ok", 4), "two": ("ok", 3)}


def test_delimited_run_failure_rules(work_db: WorkDb) -> None:
    """A delimited cell whose CONTEXT is unstorable fails whole (no parts stored), a good
    cell next to it loads, and a cell whose own text holds a NUL is keyed by its JSON spelling
    and marked 'failed' because one of its parts is unstorable."""
    b = new_binding(work_db, "delimited", ";")

    n = run(work_db, b, [("a;b", NUL_CTX, 2), ("c;d", {}, 1), ("e;f\x00", {}, 1)])
    assert n == 2

    assert {r["norm_value"] for r in table(work_db, "observed_value", b.binding_id)} == {"c", "d"}
    got = cells(work_db, b.binding_id)
    assert got["a;b"] == ("failed", [], 2)
    assert got['"e;f\\u0000"'] == ("failed", [], 1)
    assert got["c;d"][0] == "ok" and got["c;d"][2] == 1
    assert variants(work_db, b.binding_id) == {"c": ("ok", 1), "d": ("ok", 1)}


# --------------------------------------------------------------------------- the source readers


def test_pg_rows_streams_from_a_named_read_only_cursor(src_pg: PgServer) -> None:
    """`_pg_rows` streams through the named server-side cursor `std_stream` (visible in
    `pg_cursors` while the stream runs) and maps the grouped columns back to the context keys
    of the binding. More distinct groups than one ITERSIZE fetch, so the cursor is provably
    open mid-stream when the probe reads `pg_cursors`."""
    name = f"unit_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(src_pg.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.t (v text, cc text)")
            conn.execute(
                "INSERT INTO public.t SELECT 'g' || i, 'x' FROM generate_series(1, 10001) i"
            )
            conn.execute("INSERT INTO public.t VALUES ('a', 'x'), ('a', 'x'), ('b', 'y')")
        b = Binding(1, "public", "t", "v", "atomic", None, {"columns": {"country": 's."cc"'}})
        with psycopg.connect(src_pg.admin_url(name)) as src:
            rows = _pg_rows(src, b)
            first = next(rows)  # opens the cursor and takes the first block
            # pg_cursors shows this session's cursor while the stream is mid-flight:
            names = [r[0] for r in src.execute("SELECT name FROM pg_cursors")]
            assert "std_stream" in names
            got = [first, *rows]
        picked = sorted(r for r in got if r[0] in ("a", "b"))
        assert picked == [("a", {"country": "x"}, 2), ("b", {"country": "y"}, 1)]
        assert len(got) == 10003
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_ch_rows_runs_with_readonly_one(src_ch: ChServer, work_db: WorkDb) -> None:
    """`_ch_rows` sends its query with the ClickHouse setting `readonly=1` (P1-Q2 (a), the
    P0-S16 pattern): the server's own query_log records the setting the stream ran with."""
    name = f"unit_{uuid.uuid4().hex[:10]}"
    client = clickhouse_connect.get_client(
        host=src_ch.host, port=src_ch.port, username=src_ch.user, password=src_ch.password
    )
    try:
        client.command(f"CREATE DATABASE `{name}`")
        client.command(f"CREATE TABLE `{name}`.t (col String) ENGINE = MergeTree ORDER BY tuple()")
        client.insert("t", [["A"], ["a"]], column_names=["col"], database=name)
        b = new_binding(work_db, "atomic", kind="clickhouse", schema=name)
        with psycopg.connect(work_db.app_url(), autocommit=True) as work:
            assert stream_binding(work, client, b.binding_id) == 1
        client.command("SYSTEM FLUSH LOGS")
        got = client.query(
            "SELECT Settings['readonly'] FROM system.query_log "
            "WHERE type = 'QueryFinish' AND query LIKE 'SELECT toString(s.%' "
            "ORDER BY event_time DESC LIMIT 1"
        ).result_rows
        assert got and got[0][0] == "1"  # absent setting would read '', readonly=2 the same way
    finally:
        client.command(f"DROP DATABASE IF EXISTS `{name}` SYNC")
        client.close()
