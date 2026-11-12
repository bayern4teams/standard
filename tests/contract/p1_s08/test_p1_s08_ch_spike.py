"""P1-S08 contract tests T01-T03, the ClickHouse spikes (20-phase-1.md P1-S08, #117, #126).

The plan: "T01-T03 prove on ClickHouse 26.8.2.7 that the planned ALIAS expressions work". Each
test plans a confirmed ClickHouse binding (`std writeback plan`, mode D), runs the script as the
DBA, fills `std.map_<binding>` with rows of its own, loads the dictionaries, and reads the ALIAS
columns by name. A pure-SQL spike would pass without any code, so the planned expressions are
the generated ones (progress.md choice 1).
"""

from __future__ import annotations

import random
from pathlib import Path

from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import chq, noise
from p1_s08_world import ch_alias_columns, ch_case
from support.containers import ChServer, PgServer, WorkDb

DB = "p1s08_spike"


def ctx_spec(db: str) -> dict[str, object]:
    """The P1-S03 ClickHouse context of `people.skills`: the country of the person's company."""
    return {
        "columns": {"country": "j.`country`"},
        "join": f"LEFT JOIN {chq(db)}.`company` j ON j.`id` = s.`company_id`",
        "ch_context_dicts": [
            {
                "name": "country",
                "table": f"{db}.company",
                "key": "id",
                "attr": "country",
                "source_key": "company_id",
            }
        ],
    }


def test_P1_S08_T01_alias_over_complex_key_dictionary_maps_ids_and_null(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    values = noise(rng, 12)
    rows: list[list[object]] = [[i, v] for i, v in enumerate(values, 1)] + [[13, None]]
    # value -> (entity_id, status) in the map; the plan: ID 0 and status '' mean "none" -> NULL.
    mapped = {
        values[0]: (101, "resolved"),
        values[1]: (102, "resolved"),
        values[2]: (0, "needs_review"),
        values[3]: (104, ""),
    }

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB)}.t (id UInt64, skills Nullable(String)) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert("t", rows, column_names=["id", "skills"], database=DB)

    with ch_case(
        refdb, src_ch, work_db, tmp_path, database=DB, build=build, table="t", column="skills"
    ) as case:
        case.run_script()
        case.fill_map(
            ["raw_value", "entity_id", "status"],
            [[v, e, s] for v, (e, s) in mapped.items()],
        )
        case.reload()

        expected = []
        for i, v in enumerate([*values, None], 1):
            entity, status = mapped.get(v, (0, "")) if v is not None else (0, "")
            expected.append((i, entity or None, status or None))
        got = case.select("id, skills_std_id, skills_std_status", "t", "ORDER BY id")
        assert got == expected, (
            f"ALIAS columns read by name:\n got      {got}\n expected {expected}"
        )

        star = case.admin.query(
            "SELECT * FROM {db:Identifier}.t", parameters={"db": DB}
        ).column_names
        assert list(star) == ["id", "skills"], f"SELECT * returned {list(star)}"
        alias = ch_alias_columns(case, "t")
        assert alias == {
            "skills_std_id": ("Nullable(UInt64)", "ALIAS"),
            "skills_std_status": ("Nullable(String)", "ALIAS"),
        }, alias


def test_P1_S08_T02_arraymap_alias_over_array_string_column(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    v = noise(rng, 8)
    arrays = [
        [v[0], v[1], v[2]],
        [v[3], v[0]],
        [v[4]],
        [],
        [v[2], v[5], v[1]],
    ]
    # element -> (entity_id, status); D15: ClickHouse Array(UInt64) holds 0 where there is no ID.
    mapped = {v[0]: (201, "resolved"), v[1]: (202, "resolved"), v[2]: (0, "needs_review")}

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB)}.t (id UInt64, skills Array(String)) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            "t", [[i, a] for i, a in enumerate(arrays, 1)], column_names=["id", "skills"],
            database=DB,
        )  # fmt: skip

    with ch_case(
        refdb, src_ch, work_db, tmp_path,
        database=DB, build=build, table="t", column="skills", fmt="native_array",
    ) as case:  # fmt: skip
        case.run_script()
        case.fill_map(
            ["raw_value", "entity_id", "status"],
            [[k, e, s] for k, (e, s) in mapped.items()],
        )
        case.reload()

        got = case.select("id, skills_std_id, skills_std_status", "t", "ORDER BY id")
        assert len(got) == len(arrays)
        for (row_id, ids, statuses), array in zip(got, arrays, strict=True):
            want_ids = [mapped.get(x, (0, ""))[0] for x in array]
            assert list(ids) == want_ids, f"row {row_id}: IDs {ids}, expected {want_ids}"  # type: ignore[call-overload]
            assert len(statuses) == len(array), f"row {row_id}: {statuses}"  # type: ignore[arg-type]
            for x, status in zip(array, statuses, strict=True):  # type: ignore[call-overload]
                if x in mapped:
                    assert status == mapped[x][1], f"row {row_id}, {x!r}: status {status!r}"
        alias = ch_alias_columns(case, "t")
        assert alias == {
            "skills_std_id": ("Array(UInt64)", "ALIAS"),
            "skills_std_status": ("Array(String)", "ALIAS"),
        }, alias


def test_P1_S08_T03_chained_context_dictionary_gives_context_dependent_ids(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    noise_values = noise(rng, 30)
    companies = [[1, "FR"], [2, "US"], [3, "FR"], [4, "US"]]
    # (id, skills, company_id): "Paris" in a French and in a US company, one company that is not in
    # the company table (no context), a value with no map row, and noise for the type detection.
    people: list[list[object]] = [
        [1, "Paris", 1],
        [2, "Paris", 2],
        [3, "Paris", 3],
        [4, "Paris", 99],
        [5, "Lyon", 1],
        *[[100 + i, w, 1 + i % 4] for i, w in enumerate(noise_values)],
    ]
    france, usa = 1001, 1002

    def build(client: ChClient) -> None:
        client.command(
            f"CREATE TABLE {chq(DB)}.people (id UInt64, skills String, company_id UInt64) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.command(
            f"CREATE TABLE {chq(DB)}.company (id UInt64, country String) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert("people", people, column_names=["id", "skills", "company_id"], database=DB)
        client.insert("company", companies, column_names=["id", "country"], database=DB)

    with ch_case(
        refdb, src_ch, work_db, tmp_path,
        database=DB, build=build, table="people", column="skills", context=ctx_spec(DB),
    ) as case:  # fmt: skip
        case.run_script()
        case.fill_map(
            ["raw_value", "country", "entity_id", "status"],
            [["Paris", "FR", france, "resolved"], ["Paris", "US", usa, "resolved"]],
        )
        case.reload("country")

        got = case.select(
            "id, skills_std_id, skills_std_status", "people", "WHERE id <= 5 ORDER BY id"
        )
        assert got == [
            (1, france, "resolved"),  # company 1: FR
            (2, usa, "resolved"),  # company 2: US
            (3, france, "resolved"),  # company 3: FR
            (4, None, None),  # company 99 has no country: the context is '', not mapped
            (5, None, None),  # "Lyon" is not in the map
        ], got
        assert france != usa
        # The context dictionary itself: company -> country, read by the chained dictionary.
        ctx = case.admin.query(
            "SELECT dictGet({d:String}, 'country', toUInt64(number + 1)) FROM numbers(4)",
            parameters={"d": f"std.ctx_{case.binding_id}_country"},
        ).result_rows
        assert [r[0] for r in ctx] == ["FR", "US", "FR", "US"], ctx
