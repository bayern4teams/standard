"""P1-S08 contract test T06: adding the columns does not rewrite the table (research.md §2).

PostgreSQL: `pg_class.relfilenode` of the table is unchanged after the script. ClickHouse: the
bytes on disk of the active parts in `system.parts` are unchanged after adding the ALIAS columns
(an ALIAS column is metadata only). Both tests prove first that the script added the columns.
"""

from __future__ import annotations

import random
from pathlib import Path

from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import PG_NAME, chq, make_env, noise, pg_insert, pg_run, pg_source
from p1_s08_world import (
    ch_alias_columns,
    ch_case,
    pg_columns,
    pg_relfilenode,
    pg_run_script,
    prepare,
    run_plan,
)
from support.containers import ChServer, PgServer, WorkDb

ROWS = 20_000
DB = "p1s08_norewrite"


def test_P1_S08_T06_postgres_add_column_keeps_relfilenode(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, ROWS), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "D")
        script, _ = run_plan(env, PG_NAME, binding_id)

        before = pg_relfilenode(db, "public", "t")
        assert before != 0
        pg_run_script(db, script)
        assert [c[0] for c in pg_columns(db, "public", "t")] == [
            "id",
            "skills",
            "skills_std_id",
            "skills_std_status",
        ], "the script did not add the columns"
        assert pg_relfilenode(db, "public", "t") == before, "ADD COLUMN rewrote the table"


def test_P1_S08_T06_clickhouse_alias_columns_keep_the_parts(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    values = noise(rng, ROWS)

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB)}.t (id UInt64, skills String) ENGINE = MergeTree ORDER BY id"
        )
        # One insert, one part: no background merge changes the bytes during the test.
        client.insert(
            "t", [[i, v] for i, v in enumerate(values, 1)], column_names=["id", "skills"],
            database=DB,
        )  # fmt: skip

    def parts(case_admin: ChClient) -> list[tuple[str, int]]:
        rows = case_admin.query(
            "SELECT name, bytes_on_disk FROM system.parts "
            "WHERE database = {db:String} AND table = 't' AND active ORDER BY name",
            parameters={"db": DB},
        ).result_rows
        return [(r[0], r[1]) for r in rows]

    with ch_case(
        refdb, src_ch, work_db, tmp_path, database=DB, build=build, table="t", column="skills"
    ) as case:
        before = parts(case.admin)
        assert before and sum(b for _, b in before) > 0
        case.run_script()
        assert set(ch_alias_columns(case, "t")) == {"skills_std_id", "skills_std_status"}, (
            "the script did not add the ALIAS columns"
        )
        assert parts(case.admin) == before, "adding the ALIAS columns changed the parts on disk"
