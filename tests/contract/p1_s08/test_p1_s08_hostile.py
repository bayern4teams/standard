"""P1-S08 contract test T05: hostile identifiers (the P0-S03 generator, `support.gen`) for the
schema, the table and the column survive the generated DDL on PostgreSQL 16 and ClickHouse 26.8.

The test runs the plan's script as the DBA and then checks, with its own SQL, that the columns
exist under the exact names, that the grants hold, that the data is intact, that nothing else was
created or dropped, and (ClickHouse) that the ALIAS column maps a value through the dictionary.
Each case uses one kind of identifier per position (`quote`, `semicolon`, `fixed`: includes
`x"; DROP TABLE t; --`, ...). A column name is never `len63`/`len64`: `<col>_std_id` would pass the
63-byte limit (P1-S04 T04 covers that).
"""

from __future__ import annotations

import random
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest
from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import PG_NAME, as_user, chq, make_env, noise, pg_logins, pg_source
from p1_s08_world import (
    ch_alias_columns,
    ch_case,
    pg_columns,
    pg_has_column_privilege,
    pg_has_table_privilege,
    pg_run_script,
    pg_scalar,
    prepare,
    run_plan,
)
from psycopg import sql
from support import gen
from support.containers import SRC_PG_NAME, ChServer, PgServer, WorkDb

# (schema, table, column) kinds of `gen.hostile_identifier`.
PG_CASES = [
    ("quote", "semicolon", "comment"),
    ("single", "len63", "quote"),
    ("fixed", "unicode", "fixed"),
    ("unicode", "space", "single"),
    ("semicolon", "fixed", "backtick"),
]
CH_CASES = [
    ("backtick", "quote", "single"),
    ("semicolon", "comment", "backtick"),
    ("unicode", "fixed", "space"),
    ("fixed", "single", "semicolon"),
]
ROWS = 30
# ClickHouse names files after its identifiers, every non-alphanumeric byte as `%XX` (3 characters);
# the table-name limit shrinks with the encoded database name ("max length of table name for
# database ... is 45", code 69). Each generated ClickHouse name is cut to this many encoded
# characters: a Unicode name stays Unicode, with spaces, and the longest fixed names are shorter.
CH_ENCODED_MAX = 60


def ch_fit(name: str) -> str:
    """The longest prefix of `name` whose `%XX` form has at most `CH_ENCODED_MAX` characters."""
    while len(quote(name, safe="")) > CH_ENCODED_MAX:
        name = name[:-1]
    return name


@pytest.mark.parametrize("kinds", PG_CASES, ids=["-".join(k) for k in PG_CASES])
def test_P1_S08_T05_postgres_hostile_identifiers_survive_the_script(
    kinds: tuple[str, str, str],
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
) -> None:
    schema, table, col = (gen.hostile_identifier(rng, k) for k in kinds)
    values = noise(rng, ROWS)
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.execute(
                sql.SQL("CREATE TABLE {} (id int PRIMARY KEY, {} text)").format(
                    sql.Identifier(schema, table), sql.Identifier(col)
                )
            )
            conn.cursor().executemany(
                sql.SQL("INSERT INTO {} VALUES (%s, %s)").format(sql.Identifier(schema, table)),
                list(enumerate(values, 1)),
            )
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(app)))  # fmt: skip
            tables_before = conn.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname <> ALL(%s)",
                [["pg_catalog", "information_schema"]],
            ).fetchone()
        assert tables_before == (1,)

        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, table, col, "D")
        as_user(env, SRC_PG_NAME, app, password)
        script, _ = run_plan(env, PG_NAME, binding_id)
        pg_run_script(db, script)

        assert pg_columns(db, schema, table) == [
            ("id", "integer"),
            (col, "text"),
            (col + "_std_id", "bigint"),
            (col + "_std_status", "text"),
        ]
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            rows = conn.execute(
                sql.SQL("SELECT {} FROM {} ORDER BY id").format(
                    sql.Identifier(col), sql.Identifier(schema, table)
                )
            ).fetchall()
            tables_after = conn.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname <> ALL(%s)",
                [["pg_catalog", "information_schema"]],
            ).fetchone()
        assert rows == [(v,) for v in values], "the script changed or lost source rows"
        assert tables_after == (1,), f"{tables_after} tables after the script, 1 before"
        assert pg_has_table_privilege(db, app, schema, table, "SELECT")
        for name in (col + "_std_id", col + "_std_status"):
            assert pg_has_column_privilege(db, app, schema, table, name, "UPDATE"), name
        assert not pg_has_column_privilege(db, app, schema, table, col, "UPDATE")
        assert pg_scalar(
            db, "SELECT has_database_privilege(%s, %s, 'TEMPORARY')", [app, db.database]
        )


@pytest.mark.parametrize("kinds", CH_CASES, ids=["-".join(k) for k in CH_CASES])
def test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script(
    kinds: tuple[str, str, str],
    refdb: PgServer,
    src_ch: ChServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
) -> None:
    database, table, col = (ch_fit(gen.hostile_identifier(rng, k)) for k in kinds)
    values = noise(rng, ROWS)

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(database)}.{chq(table)} (id UInt64, {chq(col)} String) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            table, [[i, v] for i, v in enumerate(values, 1)], column_names=["id", col],
            database=database,
        )  # fmt: skip

    with ch_case(
        refdb, src_ch, work_db, tmp_path, database=database, build=build, table=table, column=col
    ) as case:
        before = case.admin.query(
            "SELECT count() FROM system.tables WHERE database = {db:String}",
            parameters={"db": database},
        ).result_rows
        case.run_script()
        case.fill_map(["raw_value", "entity_id", "status"], [[values[0], 301, "resolved"]])
        case.reload()

        assert ch_alias_columns(case, table) == {
            col + "_std_id": ("Nullable(UInt64)", "ALIAS"),
            col + "_std_status": ("Nullable(String)", "ALIAS"),
        }
        got = case.select(
            f"{chq(col)}, {chq(col + '_std_id')}, {chq(col + '_std_status')}",
            table,
            "ORDER BY id LIMIT 2",
        )
        assert got == [(values[0], 301, "resolved"), (values[1], None, None)], got
        assert case.select("count()", table) == [(ROWS,)], "the script changed source rows"
        after = case.admin.query(
            "SELECT count() FROM system.tables WHERE database = {db:String}",
            parameters={"db": database},
        ).result_rows
        assert after == before, f"tables of the source database: {before} before, {after} after"
