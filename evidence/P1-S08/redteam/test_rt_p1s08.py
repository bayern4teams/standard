"""P1-S08 red team round 1, the verifier's own probes (50-red-team-playbook.md, #153).

Run by copying this file into `tests/contract/p1_s08/` for the run only (removed after — the
P0-S16 pattern). Nothing here imports `standard.*` (03 §2); every expected value is the probe's
own SQL or data (D1/L2). Attacks the claims of `evidence/P1-S08/progress.md` (test-writer choices
3/4, implementer choices 2/4/5) that the contract tests do not pin:

- RT08-01: mode D `apply` with a PARTIAL DBA script — names the missing ID column, and does not
  do DDL itself (implementer choice 4; T04 only has all-columns / no-columns).
- RT08-02: ClickHouse SAME-TABLE context end to end (progress.md open question 2: no test
  covers it), plus the placeholder/no-secret claim of the script.
- RT08-03: mode W ClickHouse `apply` — without `SRC_TESTCH_DICT_PASSWORD` it refuses and changes
  nothing; with it the columns and the dictionary are real and the password never appears in the
  output (implementer choices 2/4; the tests only check the mode W plan TEXT).
- RT08-04: mode W PostgreSQL `apply` by the app user (open question 4): refused as a non-owner
  with the table unchanged; as the owner it adds the columns and the autovacuum settings.
- RT08-05: one ClickHouse table/column name holding backslash + single quote + semicolon
  together (`a\\'b;c`) — no `gen.hostile_identifier` draw mixes these three kinds.
"""

from __future__ import annotations

import random
import re
from pathlib import Path

from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import (
    CH_NAME,
    PG_NAME,
    as_user,
    ch_client,
    ch_logins,
    chq,
    make_env,
    noise,
    pg_insert,
    pg_logins,
    pg_run,
    pg_source,
    set_env,
)
from p1_s08_world import (
    q,
    ch_case,
    ch_database,
    pg_columns,
    pg_scalar,
    prepare,
    run_apply,
    run_plan,
    std_database,
)
from support.containers import SRC_CH_NAME, SRC_PG_NAME, ChServer, PgServer, WorkDb

ROWS = 8


def pg_skills_table(db: PgServer) -> list[str]:
    words = noise(random.Random(20261208), ROWS)
    pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
    pg_insert(db, "public.t", ["id", "skills"], list(enumerate(words, 1)))
    return words


def ch_alias(admin: ChClient, database: str, table: str) -> dict[str, tuple[str, str]]:
    rows = admin.query(
        "SELECT name, type, default_kind FROM system.columns "
        "WHERE database = {db:String} AND table = {t:String} AND default_kind != ''",
        parameters={"db": database, "t": table},
    ).result_rows
    return {r[0]: (r[1], r[2]) for r in rows}


def test_RT08_01_mode_d_partial_script_apply_names_column_and_does_no_ddl(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Claim (implementer choice 4 + what the implementer must know): `apply` in mode D reports
    the missing column and `std writeback plan`, and must not try DDL. T04 only tests no-columns
    and all-columns; a partial script is untested."""
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        pg_skills_table(db)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "D")
        as_user(env, SRC_PG_NAME, app, password)

        script, printed = run_plan(env, PG_NAME, binding_id)
        # RT-ALL-05 for this run: no password of any login in the plan text.
        assert password not in script and password not in printed, "a password in the plan"

        # The DBA runs only part of the script: the status column, and SELECT only.
        pg_run(db, [
            f"ALTER TABLE public.t ADD COLUMN IF NOT EXISTS {q('skills_std_status')} text",
            f"GRANT SELECT ON public.t TO {q(app)}",
        ])  # fmt: skip
        code, printed = run_apply(env, binding_id)
        assert code != 0, f"`apply` with a missing ID column exited 0:\n{printed}"
        assert "skills_std_id" in printed, f"the missing column is not named:\n{printed}"
        assert "std writeback plan" in printed, f"the plan command is not named:\n{printed}"
        assert pg_columns(db, "public", "t") == [
            ("id", "integer"),
            ("skills", "text"),
            ("skills_std_status", "text"),
        ], "mode D `apply` did DDL itself (or the check accepted a missing column)"
        assert pg_scalar(db, "SELECT count(*) FROM public.t") == ROWS


DB_SAME = "rt08_same_ctx"


def test_RT08_02_clickhouse_same_table_context_end_to_end(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Claim (implementer choice 3): a same-table ClickHouse context works — `s.` removed
    textually. No test covers it (open question 2). Also the no-secret claim of ddl.py's
    docstring: both placeholders hold, no password is in the script."""

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB_SAME)}.people (id UInt64, skills String, country String) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            "people",
            [[1, "Paris", "FR"], [2, "Paris", "US"], [3, "Paris", "DE"], [4, "Lyon", "FR"],
             [5, "Paris", ""]],  # fmt: skip
            column_names=["id", "skills", "country"],
            database=DB_SAME,
        )

    context = {"columns": {"country": "s.`country`"}}
    with ch_case(
        refdb, src_ch, work_db, tmp_path,
        database=DB_SAME, build=build, table="people", column="skills", context=context,
    ) as case:  # fmt: skip
        script = case.script
        assert "<DBA sets>" in script and "<set by DBA>" in script, "placeholders lost"
        # every PASSWORD literal of the script is a placeholder (ddl.py docstring claim)
        found = re.findall(r"PASSWORD '([^']*)'", script)
        assert found and set(found) <= {"<DBA sets>", "<set by DBA>"}, found
        assert "ifNull(toString(`country`), '')" in script, f"s. not removed:\n{script}"

        case.run_script()
        map_cols = [
            r[0]
            for r in case.admin.query(
                "SELECT name FROM system.columns WHERE database = 'std' "
                f"AND table = 'map_{case.binding_id}' ORDER BY position"
            ).result_rows
        ]
        assert map_cols == ["raw_value", "country", "entity_id", "status", "entity_ids",
                            "statuses"], map_cols  # fmt: skip

        case.fill_map(
            ["raw_value", "country", "entity_id", "status"],
            [["Paris", "FR", 1001, "resolved"], ["Paris", "US", 1002, "resolved"]],
        )
        case.reload()  # only std.dict_<b>: there is no chained context dictionary
        got = case.select("id, skills_std_id, skills_std_status", "people", "ORDER BY id")
        assert got == [
            (1, 1001, "resolved"),  # same-table context: Paris + FR
            (2, 1002, "resolved"),  # Paris + US is a different key (D15/#126)
            (3, None, None),  # Paris + DE is not in the map
            (4, None, None),  # Lyon is not in the map
            (5, None, None),  # Paris + '' (the plan: '' for the empty context)
        ], got


DB_MODEW = "rt08_modew_ch"
DICT_PW = "Rt08'PW9f3"  # holds a single quote: mode W must escape it inside SOURCE(...PASSWORD '..')


def test_RT08_03_clickhouse_mode_w_apply_needs_and_hides_the_dict_password(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Claims (implementer choices 2 and 4): mode W ClickHouse `apply` stops without
    `SRC_TESTCH_DICT_PASSWORD` with the fix, and with it runs the plan's statements itself; the
    script/output never holds a password. No test runs mode W ClickHouse `apply` at all."""
    values = noise(rng, 6)
    with (
        std_database(src_ch),
        ch_logins(src_ch, 1) as [(app, password)],
        ch_database(src_ch, DB_MODEW) as db,
    ):
        admin = ch_client(db)
        try:
            admin.command(
                f"CREATE TABLE {chq(DB_MODEW)}.t (id UInt64, skills String) "
                "ENGINE = MergeTree ORDER BY id"
            )
            admin.insert(
                "t", [[i, v] for i, v in enumerate(values, 1)],
                column_names=["id", "skills"], database=DB_MODEW,
            )  # fmt: skip
            env = make_env(tmp_path, refdb, work_db, src_ch=db)
            binding_id = prepare(env, work_db, CH_NAME, "t", "skills", "W")
            # the block user stays the source server's admin: it holds the mode-W rights
            # (EXCHANGE is a statement, not a grantable access type on 26.8, so a
            # restricted-privilege run is a separate, open question for the lead).

            code, printed = run_apply(env, binding_id)
            assert code != 0, f"mode W without the dict password exited 0:\n{printed}"
            assert "SRC_TESTCH_DICT_PASSWORD" in printed, (
                f"the fix does not name the .env key:\n{printed}"
            )
            assert ch_alias(admin, DB_MODEW, "t") == {}, "mode W created columns without a key"

            set_env(env, SRC_TESTCH_DICT_PASSWORD=DICT_PW)
            code2, printed2 = run_apply(env, binding_id)
            assert DICT_PW not in printed2, "the dict password leaked into the output"
            # OWNER-1 (recorded, not asserted away): the mode-W statement list has no CREATE
            # USER (mode D only) and the DBA runs nothing, so user `std_dict` never exists:
            # the dictionary of a mode-W ClickHouse binding can never authenticate.
            auth_fail = "std_dict: Authentication failed" in printed2
            assert code2 != 0 and auth_fail, (
                f"expected the OWNER-1 auth failure, got exit {code2}:\n{printed2[-1500:]}"
            )
            # the mode-W statements DID run before the load check (D1, own SQL): the ALIAS
            # columns and the map exist; fail-closed, the batch did not write a broken map.
            assert ch_alias(admin, DB_MODEW, "t") == {
                "skills_std_id": ("Nullable(UInt64)", "ALIAS"),
                "skills_std_status": ("Nullable(String)", "ALIAS"),
            }, "mode W did not run its own ALTER"
            maps = [
                r[0]
                for r in admin.query(
                    "SELECT name FROM system.tables WHERE database = 'std' ORDER BY name"
                ).result_rows
            ]
            assert f"map_{binding_id}" in maps, maps
            # once the DBA creates the user (the mode-D branch of the plan script does), the
            # SAME dictionary loads with the .env password: the gap is only who creates it.
            admin.command(
                f"CREATE USER IF NOT EXISTS std_dict IDENTIFIED BY '{DICT_PW.replace(chr(39), chr(92) + chr(39))}' HOST LOCAL"
            )
            admin.command(f"GRANT SELECT ON std.* TO std_dict")
            admin.command(f"SYSTEM RELOAD DICTIONARY std.dict_{binding_id}")
            admin.insert(
                f"map_{binding_id}", [[values[0], 777, "resolved"]],
                column_names=["raw_value", "entity_id", "status"], database="std",
            )  # fmt: skip
            admin.command(f"SYSTEM RELOAD DICTIONARY std.dict_{binding_id}")
            got = admin.query(
                f"SELECT skills, skills_std_id, skills_std_status FROM {chq(DB_MODEW)}.t "
                "ORDER BY id LIMIT 2"
            ).result_rows
            assert [tuple(r) for r in got] == [
                (values[0], 777, "resolved"),
                (values[1], None, None),
            ], got
        finally:
            admin.close()


def test_RT08_04_postgres_mode_w_apply_runs_its_own_ddl(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Claim (implementer choice 4): mode W `apply` runs the ALTER and the autovacuum line as the
    app user. Open question 4: no test pins which command executes mode W; the tests only run the
    mode W TEXT themselves. Both branches: a non-owner app user is refused with the table
    unchanged; the owner gets the columns and the reloptions."""
    with pg_logins(src_pg, 1) as [(app, password)], pg_source(src_pg, [(app, password)]) as db:
        pg_skills_table(db)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "W")
        as_user(env, SRC_PG_NAME, app, password)

        code, printed = run_apply(env, binding_id)
        assert code != 0, f"mode W `apply` as a non-owner exited 0:\n{printed}"
        assert pg_columns(db, "public", "t") == [
            ("id", "integer"),
            ("skills", "text"),
        ], "a refused mode W apply still changed the table"

        pg_run(db, [f"ALTER TABLE public.t OWNER TO {q(app)}"])
        code2, printed2 = run_apply(env, binding_id)
        assert code2 == 0, f"mode W `apply` as the owner exited {code2}:\n{printed2}"
        assert pg_columns(db, "public", "t") == [
            ("id", "integer"),
            ("skills", "text"),
            ("skills_std_id", "bigint"),
            ("skills_std_status", "text"),
        ]
        options = str(
            pg_scalar(
                db, "SELECT reloptions::text FROM pg_class WHERE oid = 'public.t'::regclass"
            )
        )
        for setting in ("autovacuum_vacuum_scale_factor=0", "autovacuum_vacuum_threshold=10000"):
            assert setting in options, f"reloptions {options}"
        assert pg_scalar(db, "SELECT count(*) FROM public.t") == ROWS


DB_HOSTILE = "rt08_ch_hostile"
HOSTILE_TABLE = "rt08a\\'b;c"  # backslash + single quote + semicolon in ONE name
HOSTILE_COL = "rt08b\\'c;d"


def test_RT08_05_clickhouse_compound_hostile_name_survives_the_script(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-SQLI-01 beyond the generator: no `gen.hostile_identifier` draw mixes backslash, single
    quote and semicolon into one identifier; `ch_ident`/`ch_str` escape backslash and `'`, and the
    tests' ClickHouse splitter only respects `;` outside quotes/backticks."""
    values = noise(rng, 6)

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB_HOSTILE)}.{chq(HOSTILE_TABLE)} "
            f"(id UInt64, {chq(HOSTILE_COL)} String) ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            HOSTILE_TABLE,
            [[i, v] for i, v in enumerate(values, 1)],
            column_names=["id", HOSTILE_COL],
            database=DB_HOSTILE,
        )  # fmt: skip

    with ch_case(
        refdb, src_ch, work_db, tmp_path,
        database=DB_HOSTILE, build=build, table=HOSTILE_TABLE, column=HOSTILE_COL,
    ) as case:  # fmt: skip
        tables_before = case.admin.query(
            "SELECT count() FROM system.tables WHERE database = {db:String}",
            parameters={"db": DB_HOSTILE},
        ).result_rows
        case.run_script()
        assert ch_alias(case.admin, DB_HOSTILE, HOSTILE_TABLE) == {
            HOSTILE_COL + "_std_id": ("Nullable(UInt64)", "ALIAS"),
            HOSTILE_COL + "_std_status": ("Nullable(String)", "ALIAS"),
        }, "the ALIAS columns of the hostile table"
        case.fill_map(
            ["raw_value", "entity_id", "status"], [[values[0], 881, "resolved"]]
        )
        case.reload()
        got = case.select(
            f"{chq(HOSTILE_COL)}, {chq(HOSTILE_COL + '_std_id')}, "
            f"{chq(HOSTILE_COL + '_std_status')}",
            HOSTILE_TABLE,
            "ORDER BY id LIMIT 2",
        )
        assert got == [(values[0], 881, "resolved"), (values[1], None, None)], got
        assert case.select("count()", HOSTILE_TABLE) == [(6,)], "source rows changed"
        after = case.admin.query(
            "SELECT count() FROM system.tables WHERE database = {db:String}",
            parameters={"db": DB_HOSTILE},
        ).result_rows
        assert after == tables_before, f"tables: {tables_before} before, {after} after"
