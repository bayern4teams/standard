"""P1-S03 contract test T07 (20-phase-1.md P1-S03, "Row key", #128): PostgreSQL gets the primary
key, else the first unique index whose columns are all NOT NULL, else NULL; ClickHouse tables get
no row key (writes go through ALIAS columns, D14).
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s03_world import (
    CH_NAME,
    PG_NAME,
    binding,
    ch_client,
    ch_source,
    chq,
    make_env,
    noise,
    pg_insert,
    pg_run,
    pg_source,
    suggest_ok,
)
from support.containers import ChServer, PgServer, WorkDb

# table -> (DDL, integer columns, expected row key). Every table has a text column `skills`, which
# is the bound column.
TABLES: dict[str, tuple[list[str], list[str], list[str] | None]] = {
    # the primary key, in the order of its columns (not of the table's)
    "t_pk": (
        ["CREATE TABLE public.t_pk (a int, b int, skills text, PRIMARY KEY (b, a))"],
        ["a", "b"],
        ["b", "a"],
    ),
    # a unique index on a nullable column is no key
    "t_unique_nullable": (
        [
            "CREATE TABLE public.t_unique_nullable (id int, skills text)",
            "CREATE UNIQUE INDEX ON public.t_unique_nullable (id)",
        ],
        ["id"],
        None,
    ),
    # a unique index whose columns are all NOT NULL
    "t_unique_not_null": (
        [
            "CREATE TABLE public.t_unique_not_null (x int NOT NULL, y int NOT NULL, skills text)",
            "CREATE UNIQUE INDEX ON public.t_unique_not_null (y, x)",
        ],
        ["x", "y"],
        ["y", "x"],
    ),
    # a primary key wins over a unique NOT NULL index
    "t_pk_and_unique": (
        [
            "CREATE TABLE public.t_pk_and_unique (u int NOT NULL, p int PRIMARY KEY, skills text)",
            "CREATE UNIQUE INDEX ON public.t_pk_and_unique (u)",
        ],
        ["u", "p"],
        ["p"],
    ),
    "t_none": (["CREATE TABLE public.t_none (skills text)"], [], None),
}


def test_P1_S03_T07_postgres_row_key(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        for name, (ddl, ints, _) in TABLES.items():
            pg_run(db, ddl)
            row = (*range(1, len(ints) + 1), noise(rng, 1)[0])
            pg_insert(db, f"public.{name}", [*ints, "skills"], [row])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
    for name, (_, _, expected) in TABLES.items():
        assert binding(work_db, name, "skills")["row_key"] == expected, name


def test_P1_S03_T07_clickhouse_row_key_is_null(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with ch_source(src_ch) as db:
        client = ch_client(db)
        try:
            client.command(
                f"CREATE TABLE {chq(db.database)}.t (id UInt64, skills String) "
                "ENGINE = MergeTree ORDER BY id"
            )
            client.insert(
                "t", [[i, w] for i, w in enumerate(noise(rng, 30), 1)],
                column_names=["id", "skills"], database=db.database,
            )  # fmt: skip
        finally:
            client.close()
        env = make_env(tmp_path, refdb, work_db, src_ch=db)
        suggest_ok(env, CH_NAME)
    row = binding(work_db, "t", "skills")
    assert row["row_key"] is None, f"ClickHouse row key {row['row_key']!r}, not NULL"
    assert row["entity_type"] == "skill", row["entity_type"]
