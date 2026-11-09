"""Unit tests of standard.values.stream and standard.values.split (P1-S02): the stream queries
as text, and `ingest` against a real stdwork database with rows written by the test (the contract
tests reach these only through a source database)."""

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

from standard.values.split import split_cell
from standard.values.stream import (
    BATCH,
    Binding,
    ch_query,
    context_hash,
    ingest,
    pg_query,
    stream_binding,
)


def binding(
    fmt: str = "atomic", ctx: dict[str, Any] | None = None, delim: str | None = None
) -> Binding:
    return Binding(7, "public", "t", "col", fmt, delim, ctx or {})


# --------------------------------------------------------------------------- query text


def test_pg_query_atomic_without_context() -> None:
    assert pg_query(binding()).as_string(None) == (
        'SELECT s."col"::text AS v, count(*) AS n FROM "public"."t" s  '
        'WHERE s."col" IS NOT NULL GROUP BY 1'
    )


def test_pg_query_with_context_join_and_unnest() -> None:
    b = binding(
        "native_array",
        {
            "columns": {"country": 's."cc"', "domain": 'j."web"'},
            "join": "LEFT JOIN x j ON j.id = s.id",
        },
    )

    assert pg_query(b).as_string(None) == (
        'SELECT u.e::text AS v, (s."cc")::text AS "c_country", (j."web")::text AS "c_domain", '
        'count(*) AS n FROM "public"."t" s LEFT JOIN x j ON j.id = s.id, unnest(s."col") AS u(e) '
        "WHERE u.e IS NOT NULL GROUP BY 1, 2, 3"
    )


def test_ch_query_atomic_and_array() -> None:
    ctx = {"columns": {"country": "s.`cc`"}}

    assert ch_query(binding("atomic", ctx)) == (
        "SELECT toString(s.`col`) AS v, ifNull(toString(s.`cc`), '') AS `c_country`, "
        "count() AS n FROM `public`.`t` AS s  WHERE s.`col` IS NOT NULL GROUP BY 1, 2"
    )
    assert ch_query(binding("native_array")) == (
        "SELECT toString(e) AS v, count() AS n FROM `public`.`t` AS s  ARRAY JOIN s.`col` AS e "
        "WHERE e IS NOT NULL GROUP BY 1"
    )


def test_unknown_context_key_is_refused_with_the_allowed_keys() -> None:
    with pytest.raises(ValueError, match="unknown context key planet.*country"):
        pg_query(binding(ctx={"columns": {"planet": "s.x"}}))
    with pytest.raises(ValueError, match="unknown context key planet"):
        ch_query(binding(ctx={"columns": {"planet": "s.x"}}))


def test_hostile_names_are_quoted() -> None:
    b = Binding(1, 's"x', "t`1", 'c"; DROP TABLE t; --', "atomic", None, {})

    assert '"s""x"."t`1"' in pg_query(b).as_string(None)
    assert 'c""; DROP TABLE t; --' in pg_query(b).as_string(None)
    assert '`s"x`.`t``1`' in ch_query(b)


# --------------------------------------------------------------------------- split edge cases


def test_split_edges() -> None:
    assert split_cell("[" * 100000, "json_array") is None  # RecursionError, not a crash
    assert split_cell("[1, 2]", "unknown_format") == ["[1, 2]"]
    with pytest.raises(ValueError, match="delimiter"):
        split_cell("a,b", "delimited", None)
    with pytest.raises(ValueError, match="delimiter"):
        split_cell("a,b", "delimited", "")


def test_context_hash_is_hex_sha256() -> None:
    assert context_hash({}) == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"


# --------------------------------------------------------------------------- ingest


def new_binding(work_db: WorkDb, fmt: str = "atomic", delim: str | None = None) -> Binding:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('unit', 'system', 'binding.confirm', 'binding', 'unit') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) "
            "VALUES ('u', 'postgres', 'SRC_U_') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, value_format, delimiter, status, event_id) "
            "VALUES (%s, 'public', 't', 'col', 'text', %s, %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], fmt, delim, ev[0]],
        ).fetchone()
        assert row is not None
    return Binding(row[0], "public", "t", "col", fmt, delim, {})


def table(work_db: WorkDb, name: str, binding_id: int) -> list[dict[str, Any]]:
    query = sql.SQL("SELECT * FROM work.{} WHERE binding_id = %s ORDER BY 1, 2, 3")
    with psycopg.connect(work_db.admin_url(), row_factory=dict_row) as conn:
        return conn.execute(query.format(sql.Identifier(name)), [binding_id]).fetchall()


def run(work_db: WorkDb, b: Binding, rows: list[Any]) -> int:
    with psycopg.connect(work_db.app_url(), autocommit=True) as work:
        return ingest(work, b, rows)


def test_case_variants_merge_and_the_first_spelling_is_displayed(work_db: WorkDb) -> None:
    b = new_binding(work_db)

    n = run(work_db, b, [("Acme Corp", {}, 3), ("ACME  corp", {}, 2), ("other", {}, 1)])

    values = {r["norm_value"]: r for r in table(work_db, "observed_value", b.binding_id)}
    assert n == 2 and set(values) == {"acme corp", "other"}
    assert values["acme corp"]["occurrences"] == 5
    assert values["acme corp"]["display_value"] == "Acme Corp"
    assert values["acme corp"]["context_hash"] == context_hash({})
    variants = {
        r["raw_value"]: r["occurrences"] for r in table(work_db, "raw_variant", b.binding_id)
    }
    assert variants == {"Acme Corp": 3, "ACME  corp": 2, "other": 1}


def test_counts_are_replaced_not_summed_and_absent_values_keep_a_zero_row(work_db: WorkDb) -> None:
    b = new_binding(work_db)
    run(work_db, b, [("a", {}, 4), ("b", {}, 2)])
    ids = {r["norm_value"]: r["value_id"] for r in table(work_db, "observed_value", b.binding_id)}

    run(work_db, b, [("a", {}, 4)])
    run(work_db, b, [("a", {}, 1)])

    values = {r["norm_value"]: r for r in table(work_db, "observed_value", b.binding_id)}
    assert {k: v["occurrences"] for k, v in values.items()} == {"a": 1, "b": 0}
    assert {k: v["value_id"] for k, v in values.items()} == ids
    variants = {
        r["raw_value"]: r["occurrences"] for r in table(work_db, "raw_variant", b.binding_id)
    }
    assert variants == {"a": 1, "b": 0}


def test_null_context_is_json_null_and_differs_from_empty(work_db: WorkDb) -> None:
    b = new_binding(work_db)

    run(work_db, b, [("x", {"country": None}, 1), ("x", {"country": ""}, 2), ("x", {}, 4)])

    rows = table(work_db, "observed_value", b.binding_id)
    assert sorted((json.dumps(r["context"]), r["occurrences"]) for r in rows) == [
        ('{"country": ""}', 2),
        ('{"country": null}', 1),
        ("{}", 4),
    ]
    assert len({r["context_hash"] for r in rows}) == 3


def test_delimited_cells_keep_part_order_and_count_repeated_parts(work_db: WorkDb) -> None:
    b = new_binding(work_db, "delimited", ";")

    run(work_db, b, [("b; A ;;b", {}, 2), ("a", {}, 1)])

    values = {r["norm_value"]: r for r in table(work_db, "observed_value", b.binding_id)}
    assert {k: v["occurrences"] for k, v in values.items()} == {"b": 4, "a": 3}
    cells = {r["raw_cell"]: r for r in table(work_db, "raw_cell", b.binding_id)}
    cell = cells["b; A ;;b"]
    assert (cell["split_status"], cell["occurrences"]) == ("ok", 2)
    assert cells["a"]["part_value_ids"] == [values["a"]["value_id"]]
    assert cell["part_value_ids"] == [values["b"]["value_id"], values["a"]["value_id"]] + [
        values["b"]["value_id"]
    ]
    variants = {
        r["raw_value"]: r["occurrences"] for r in table(work_db, "raw_variant", b.binding_id)
    }
    assert variants == {"b": 4, "A": 2, "a": 1}


def test_unclear_json_cell_has_no_parts_and_no_value(work_db: WorkDb) -> None:
    b = new_binding(work_db, "json_array")

    run(work_db, b, [('["x", 2]', {}, 1), ("[1.5]", {}, 3)])

    assert {r["norm_value"] for r in table(work_db, "observed_value", b.binding_id)} == {"x", "2"}
    cells = {r["raw_cell"]: r for r in table(work_db, "raw_cell", b.binding_id)}
    assert cells["[1.5]"]["split_status"] == "unclear" and cells["[1.5]"]["part_value_ids"] == []
    assert (
        cells["[1.5]"]["occurrences"] == 3
        and len(cells["['x', 2]".replace("'", '"')]["part_value_ids"]) == 2
    )


def test_a_value_split_over_two_batches_is_added_up(work_db: WorkDb) -> None:
    b = new_binding(work_db)
    rows = [("a", {}, 1)] + [(f"pad{i}", {}, 1) for i in range(BATCH)] + [("A", {}, 2)]

    n = run(work_db, b, rows)

    values = {r["norm_value"]: r for r in table(work_db, "observed_value", b.binding_id)}
    assert (
        n == BATCH + 1 and values["a"]["occurrences"] == 3 and values["a"]["display_value"] == "a"
    )


def test_a_failing_run_changes_nothing(work_db: WorkDb) -> None:
    b = new_binding(work_db)
    run(work_db, b, [("a", {}, 4)])

    def broken() -> Any:
        yield ("a", {}, 1)
        raise RuntimeError("source went away")

    with psycopg.connect(work_db.app_url(), autocommit=True) as work:
        with pytest.raises(RuntimeError, match="source went away"):
            ingest(work, b, broken())
        assert [r["occurrences"] for r in table(work_db, "observed_value", b.binding_id)] == [4]
        ingest(work, b, [("a", {}, 6)])  # the connection and the temp tables are usable again

    assert [r["occurrences"] for r in table(work_db, "observed_value", b.binding_id)] == [6]


def test_stream_binding_refuses_a_missing_binding_and_one_without_a_format(work_db: WorkDb) -> None:
    with (
        psycopg.connect(work_db.app_url(), autocommit=True) as work,
        pytest.raises(ValueError, match="no binding 999"),
    ):
        stream_binding(work, work, 999)
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('unit', 'system', 'binding.suggest', 'binding', 'unit') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) "
            "VALUES ('u', 'postgres', 'SRC_U_') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, status, event_id) VALUES (%s, 'public', 't', 'c', 'text', 'suggested', %s) "
            "RETURNING binding_id",
            [db[0], ev[0]],
        ).fetchone()
        assert row is not None
    with (
        psycopg.connect(work_db.app_url(), autocommit=True) as work,
        pytest.raises(ValueError, match="no value_format"),
    ):
        stream_binding(work, work, row[0])


# --------------------------------------------------------------------------- the two sources


def _binding_row(
    work_db: WorkDb, kind: str, schema: str, context: dict[str, Any], table_name: str = "t"
) -> int:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('unit', 'system', 'binding.confirm', 'binding', 'unit') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('u', %s, 'SRC_U_') "
            "ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind RETURNING db_id",
            [kind],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, value_format, context, status, event_id) "
            "VALUES (%s, %s, %s, 'v', 'text', 'atomic', %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], schema, table_name, json.dumps(context), ev[0]],
        ).fetchone()
    assert row is not None
    return int(row[0])


def _counts(work_db: WorkDb, binding_id: int) -> dict[tuple[str, str], int]:
    rows = table(work_db, "observed_value", binding_id)
    return {(r["norm_value"], json.dumps(r["context"])): r["occurrences"] for r in rows}


def test_stream_binding_from_postgres_in_a_read_only_transaction(
    src_pg: PgServer, work_db: WorkDb
) -> None:
    name = f"unit_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(src_pg.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.t (v text, c text)")
            conn.execute("CREATE TABLE public.t2 (v text, c text)")
            conn.execute("INSERT INTO public.t2 VALUES ('b', 'y')")
            conn.execute("CREATE TABLE public.log (n int)")
            conn.execute(
                "CREATE FUNCTION public.w() RETURNS text LANGUAGE sql VOLATILE AS "
                "$$ WITH i AS (INSERT INTO public.log VALUES (1) RETURNING 1) SELECT 'x' $$"
            )
            conn.execute(
                "INSERT INTO public.t VALUES ('A', 'x'), ('a', 'x'), ('a', NULL), (NULL, 'x')"
            )
        ctx = {"columns": {"country": 's."c"'}}
        bid = _binding_row(work_db, "postgres", "public", ctx)
        with (
            psycopg.connect(work_db.app_url(), autocommit=True) as work,
            psycopg.connect(src_pg.admin_url(name)) as src,
        ):
            assert stream_binding(work, src, bid) == 2
        assert _counts(work_db, bid) == {
            ("a", '{"country": "x"}'): 2,
            ("a", '{"country": null}'): 1,
        }
        write_ctx = {"columns": {"country": "public.w()"}}
        bad = _binding_row(work_db, "postgres", "public", write_ctx, "t2")
        with (
            psycopg.connect(work_db.app_url(), autocommit=True) as work,
            psycopg.connect(src_pg.admin_url(name)) as src,
            pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
        ):
            stream_binding(work, src, bad)
        with psycopg.connect(src_pg.admin_url(name)) as conn:
            assert conn.execute("SELECT count(*) FROM public.log").fetchone() == (0,)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_stream_binding_from_clickhouse_with_null_context_as_empty(
    src_ch: ChServer, work_db: WorkDb
) -> None:
    name = f"unit_{uuid.uuid4().hex[:10]}"
    client = clickhouse_connect.get_client(
        host=src_ch.host, port=src_ch.port, username=src_ch.user, password=src_ch.password
    )
    try:
        client.command(f"CREATE DATABASE `{name}`")
        client.command(
            f"CREATE TABLE `{name}`.t (v Nullable(String), c Nullable(String)) "
            "ENGINE = MergeTree ORDER BY tuple()"
        )
        client.insert(
            "t",
            [["A", "x"], ["a", "x"], ["a", None], ["a", ""], [None, "x"]],
            column_names=["v", "c"],
            database=name,
        )
        bid = _binding_row(work_db, "clickhouse", name, {"columns": {"country": "s.`c`"}})
        with psycopg.connect(work_db.app_url(), autocommit=True) as work:
            assert stream_binding(work, client, bid) == 2
        assert _counts(work_db, bid) == {
            ("a", '{"country": "x"}'): 2,
            ("a", '{"country": ""}'): 2,
        }
    finally:
        client.command(f"DROP DATABASE IF EXISTS `{name}` SYNC")
        client.close()
