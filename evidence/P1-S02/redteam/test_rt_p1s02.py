"""Red-team probes of P1-S02 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P1-S02/redteam/test_rt_p1s02.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines. Probes assert nothing about the
verdict, so that every probe runs and prints; they only fail on a probe error."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p1_s02")]

from p1_s02_helpers import Case, Run, ch_client, ch_database, chq, pg_database  # noqa: E402
from support.containers import ChServer, PgServer, WorkDb, refdb, src_ch, src_pg, work_db  # noqa: E402, F401

QUERY_OBSERVED = (
    "SELECT norm_value, context, occurrences FROM work.observed_value ORDER BY value_id"
)


def say(tag: str, text: str) -> None:
    print(f"RT {tag} {text}", flush=True)


def outcome(run: Run) -> str:
    try:
        run.stream()
    except Exception as exc:  # the probe reports every kind of failure
        return f"ERR {type(exc).__name__}: {str(exc).splitlines()[0][:110]}"
    return "OK"


def rows(work: WorkDb, text: str, args: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(text, args).fetchall()  # type: ignore[call-overload]


def bind(
    work: WorkDb,
    kind: str,
    schema: str,
    table: str,
    column: str,
    fmt: str,
    context: dict[str, Any],
    delimiter: str | None = None,
    data_type: str = "text",
) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('rt', 'system', 'binding.confirm', 'binding', 'rt') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('rt', %s, 'SRC_RT_') "
            "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING db_id",
            [kind],
        ).fetchone()
        if ev is None or db is None:
            raise RuntimeError("no row")
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, delimiter, context, status, event_id) "
            "VALUES (%s, %s, %s, %s, %s, 'skill', %s, %s, %s, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], schema, table, column, data_type, fmt, delimiter, json.dumps(context), ev[0]],
        ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    return int(row[0])


def pg_table(db: PgServer, cells: list[tuple[str | None, str | None]], vtype: str = "text") -> None:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        conn.execute(f"CREATE TABLE public.t (id serial PRIMARY KEY, v {vtype}, country text)")  # noqa: S608
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO public.t (v, country) VALUES (%s, %s)", cells)


def pg_run(work: WorkDb, db: PgServer, fmt: str, delim: str | None = None) -> Run:
    case = Case(fmt, delim, False)
    bid = bind(
        work, "postgres", "public", "t", "v", fmt, {"columns": {"country": 's."country"'}}, delim
    )
    return Run("postgres", case, bid, work, db)


def snapshot(work: WorkDb, bid: int) -> list[Any]:
    return [
        rows(work, f"SELECT {c} FROM work.{t} WHERE binding_id = %s ORDER BY 1", [bid])  # noqa: S608
        for t, c in (
            ("observed_value", "value_id, norm_value, occurrences"),
            ("raw_variant", "raw_value, occurrences"),
            ("raw_cell", "raw_cell, occurrences"),
        )
    ]


# ------------------------------------------------------------------ RT-1: hostile JSON text


@pytest.mark.parametrize(
    "tag, cell",
    [
        ("lone-surrogate", r'["\ud800"]'),
        ("nul-escape", r'["a\u0000b"]'),
        ("nul-escape-in-atomic-looking-array", r'["ok", "\u0000"]'),
    ],
)
def test_rt1_hostile_json_cell(request: pytest.FixtureRequest, tag: str, cell: str) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        pg_table(db, [('["good one"]', "DE"), (cell, "DE"), ('["good one", "two"]', "DE")])
        run = pg_run(wdb, db, "json_array")
        res = outcome(run)
        snap = snapshot(wdb, run.binding_id)
        say(
            f"1.{tag}",
            f"stream={res} observed={len(snap[0])} variants={len(snap[1])} cells={len(snap[2])}",
        )
        say(f"1.{tag}", f"cells={snap[2]}")


# ------------------------------------------------------------------ RT-2: NUL from ClickHouse


def test_rt2_clickhouse_nul_byte(request: pytest.FixtureRequest) -> None:
    sch = request.getfixturevalue("src_ch")
    wdb = request.getfixturevalue("work_db")
    with ch_database(sch) as db:
        client = ch_client(db)
        try:
            client.command(
                f"CREATE TABLE {chq(db.database)}.t (id UInt64, v Nullable(String), "
                "country Nullable(String)) ENGINE = MergeTree ORDER BY id"
            )
            client.insert(
                "t",
                [[1, "Python", "DE"], [2, "SQL", "DE"]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
            bid = bind(
                wdb,
                "clickhouse",
                db.database,
                "t",
                "v",
                "atomic",
                {"columns": {"country": "s.`country`"}},
                data_type="String",
            )
            run = Run("clickhouse", Case("atomic", None, False), bid, wdb, db)
            say("2", f"clean run={outcome(run)}")
            before = snapshot(wdb, bid)
            client.insert(
                "t",
                [[3, "Ru\x00st", "DE"]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
            say("2", f"run with NUL value={outcome(run)}")
            after = snapshot(wdb, bid)
            say("2", f"state unchanged after failed run (atomic): {before == after}")
            client.command(
                f"ALTER TABLE {chq(db.database)}.t DELETE WHERE id = 3 SETTINGS mutations_sync = 2"
            )
            client.insert(
                "t",
                [[4, "ok", "D\x00E"]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
            say("2", f"run with NUL in context={outcome(run)}")
        finally:
            client.close()


# ------------------------------------------------------------------ RT-3: split_cell hostility


def test_rt3_split_cell_units(request: pytest.FixtureRequest) -> None:
    from standard.values.split import split_cell

    cases = {
        "deep-nesting": "[" * 200_000 + "]" * 200_000,
        "4400-digit-int": "[" + "9" * 4400 + "]",
        "NaN": "[NaN]",
        "1e999": "[1e999]",
        "-0": "[-0]",
        "bool": "[true]",
        "null-member": '["a", null]',
        "empty-list": "[]",
        "padded": '  ["a"]  ',
        "bom": '﻿["a"]',
        "empty-string-part": '["", " "]',
        "json-string-not-list": '"abc"',
        "dup-parts": '["Python", "python", " PYTHON "]',
        "trailing-junk": '["a"] x',
    }
    for tag, raw in cases.items():
        try:
            res: Any = split_cell(raw, "json_array")
        except Exception as exc:  # report every failure kind
            res = f"RAISED {type(exc).__name__}: {str(exc)[:60]}"
        say("3.json", f"{tag}: {res!r}"[:150])
    for tag, raw, delim in [
        ("all-empty", ",,,", ","),
        ("space-delim", "a  b   c", " "),
        ("nbsp-strip", "a; b ;c", ";"),
        ("zero-width-part", "a;​;c", ";"),
        ("multichar-delim", "a||b|c", "||"),
        ("regex-delim", "a.b*c", "."),
        ("empty-delim", "a,b", ""),
        ("none-delim", "a,b", None),
    ]:
        try:
            res = split_cell(raw, "delimited", delim)
        except Exception as exc:
            res = f"RAISED {type(exc).__name__}: {str(exc)[:70]}"
        say("3.delim", f"{tag}: {res!r}")


# ------------------------------------------------------------------ RT-4: blanks


def test_rt4_blank_values(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        pg_table(db, [("", "DE"), (" ", "DE"), ("\u200b", "DE"), ("x", None), ("X ", "")])
        run = pg_run(wdb, db, "atomic")
        say("4", f"stream={outcome(run)}")
        got = rows(wdb, QUERY_OBSERVED)
        say("4", f"observed={got}")


def test_rt4b_native_array_with_join_context(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.company (id int PRIMARY KEY, website text)")
            conn.execute("INSERT INTO public.company VALUES (1, 'one.test'), (2, 'two.test')")
            conn.execute(
                "CREATE TABLE public.t (id serial PRIMARY KEY, v text[], country text, cid int)"
            )
            conn.execute(
                "INSERT INTO public.t (v, country, cid) VALUES "
                "(ARRAY['A', 'a', NULL, 'B'], 'DE', 1), ('{}', 'DE', 1), (NULL, 'DE', 1), "
                "(ARRAY['A'], 'DE', 2), (ARRAY['A'], 'DE', NULL)"
            )
        ctx = {
            "columns": {"country": 's."country"', "domain": 'j."website"'},
            "join": 'LEFT JOIN "public"."company" j ON j."id" = s."cid"',
        }
        bid = bind(wdb, "postgres", "public", "t", "v", "native_array", ctx, data_type="text[]")
        run = Run("postgres", Case("native_array", None, True), bid, wdb, db)
        say("4b", f"stream={outcome(run)}")
        got = rows(wdb, QUERY_OBSERVED)
        say("4b", f"observed={got} (hand count: a/one=2, b/one=1, a/two=1, a/null=1)")


# ------------------------------------------------------------------ RT-5: hostile identifiers


def test_rt5_hostile_identifiers_and_read_only(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        table, col = 'ta"b; DROP TABLE canary; --', 'v"; DROP TABLE canary; --'
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE canary (x int)")
            conn.execute("CREATE SEQUENCE sq")
            conn.execute(
                sql.SQL("CREATE TABLE {} ({} text, country text)").format(
                    sql.Identifier(table), sql.Identifier(col)
                )
            )
            conn.execute(
                sql.SQL("INSERT INTO {} VALUES ('a', 'DE'), ('b', 'FR')").format(
                    sql.Identifier(table)
                )
            )
        ctx: dict[str, Any] = {"columns": {"country": 's."country"'}}
        bid = bind(wdb, "postgres", "public", table, col, "atomic", ctx)
        run = Run("postgres", Case("atomic", None, False), bid, wdb, db)
        say("5.ident", f"stream={outcome(run)} observed={len(snapshot(wdb, bid)[0])}")
        left = rows_src(db, "SELECT to_regclass('canary') IS NOT NULL")
        say("5.ident", f"canary table still there: {left}")
        # an accidental write function in a context expression must be refused by READ ONLY
        with psycopg.connect(wdb.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET context = %s WHERE binding_id = %s",
                [json.dumps({"columns": {"country": "nextval('sq')"}}), bid],
            )
        say("5.ro", f"stream with nextval in context={outcome(run)}")
        say("5.ro", f"sequence is_called after: {rows_src(db, Q_SQ)}")
        with psycopg.connect(wdb.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET context = %s WHERE binding_id = %s",
                [json.dumps({"columns": {"bogus": "1"}}), bid],
            )
        say("5.key", f"unknown context key={outcome(run)}")


Q_SQ = "SELECT is_called FROM sq"


def rows_src(db: PgServer, text: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        return conn.execute(text).fetchall()  # type: ignore[call-overload]


# ------------------------------------------------------------------ RT-6: concurrent runs


def test_rt6_concurrent_runs(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        pg_table(db, [(f"v{i % 4000}", f"C{i % 3}") for i in range(12_000)])
        run = pg_run(wdb, db, "atomic")
        results: list[str] = []

        def go() -> None:
            results.append(outcome(run))

        threads = [threading.Thread(target=go) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        say("6", f"three concurrent runs: {results}")
        n, total = rows(
            wdb,
            "SELECT count(*), sum(occurrences) FROM work.observed_value WHERE binding_id = %s",
            [run.binding_id],
        )[0]
        want = rows_src(db, "SELECT count(*) FROM (SELECT DISTINCT v, country FROM t) x")[0][0]
        say("6", f"observed rows={n} (want {want}) occurrences={total} (want 12000)")
        say("6", f"one more run after the race: {outcome(run)}")


# ------------------------------------------------------------------ RT-7: identity across runs


def test_rt7_value_id_stable_and_zero_then_back(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    with pg_database(spg) as db:
        pg_table(db, [('["A","B"]', "DE"), ('["B"]', "DE"), ('["A","B"]', "DE")])
        run = pg_run(wdb, db, "json_array")
        say("7", f"run1={outcome(run)}")
        s1 = snapshot(wdb, run.binding_id)
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("DELETE FROM t")
        say("7", f"run2 (empty source)={outcome(run)}")
        s2 = snapshot(wdb, run.binding_id)
        say("7", f"after empty source: values={s2[0]} cells={s2[2]}")
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("INSERT INTO t (v, country) VALUES ('[\"A\",\"B\"]', 'DE')")
        say("7", f"run3 (one row back)={outcome(run)}")
        s3 = snapshot(wdb, run.binding_id)
        say(
            "7",
            f"value_ids stable across all three: {[r[0] for r in s1[0]] == [r[0] for r in s3[0]]}",
        )
        say("7", f"run3 values={s3[0]} cells={s3[2]}")


# ------------------------------------------------------------------ RT-8: claims by own SQL


Q_IDX = (
    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'work' AND indexname IN "
    "('observed_value_key', 'raw_variant_key', 'raw_cell_key', 'candidate_rejection_lookup') "
    "ORDER BY 1"
)
Q_CON = (
    "SELECT conrelid::regclass::text, conname, contype FROM pg_constraint WHERE conrelid IN "
    "('work.observed_value'::regclass, 'work.raw_variant'::regclass, 'work.raw_cell'::regclass) "
    "AND contype IN ('u', 'p') ORDER BY 1, 2"
)
Q_FN = "SELECT provolatile, proisstrict, proacl::text FROM pg_proc WHERE proname = 'text_sha256'"
Q_LEN = "SELECT length(norm_value), occurrences FROM work.observed_value ORDER BY 1, 2"
Q_DUP = (
    "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, "
    "occurrences) SELECT binding_id, norm_value, context_hash, display_value, 1 "
    "FROM work.observed_value LIMIT 1"
)


def test_rt8_own_sql_claims(request: pytest.FixtureRequest) -> None:
    spg = request.getfixturevalue("src_pg")
    wdb = request.getfixturevalue("work_db")
    say("8", f"indexes={rows(wdb, Q_IDX)}")
    say("8", f"constraints left on the three tables={rows(wdb, Q_CON)}")
    say("8", f"text_sha256={rows(wdb, Q_FN)}")
    with pg_database(spg) as db:
        big_a = "x" * 10_000 + "a"
        big_b = "x" * 10_000 + "b"
        pg_table(db, [(big_a, "DE"), (big_a, "DE"), (big_b, "DE"), (f'["{big_a}"]', "DE")])
        run = pg_run(wdb, db, "atomic")
        say("8", f"10KB atomic runs={outcome(run)},{outcome(run)}")
        say("8", f"observed rows (len, occ)={rows(wdb, Q_LEN)}")
        res = ""
        with psycopg.connect(wdb.admin_url(), autocommit=True) as conn:
            try:
                conn.execute(Q_DUP)
                res = "duplicate ACCEPTED"
            except psycopg.errors.UniqueViolation:
                res = "duplicate refused"
        say("8", f"hand duplicate: {res}")
