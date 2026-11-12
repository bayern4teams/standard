"""P1-S12 contract test T04: chained context (20-phase-1.md P1-S12 and "Binding context", #126).

The context of the binding is the country of the row's company, read from another ClickHouse table
by the chained dictionary `std.ctx_<b>_country`. Two companies with the same location value and
different countries get different IDs. A context table whose key is not unique has its ALIAS
context dropped when the binding is confirmed (P1-S03); the values that depend on the context then
show `ambiguous`. Apply reloads the chained context dictionaries (step 6).
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import new_name, noise
from p1_s09_world import canon, oracle, work_rows
from p1_s12_world import (
    assert_all_written,
    assert_dictionary_loaded,
    ch_world,
    compare_atomic,
    cycle_state,
    plant,
    read_atomic,
)
from support.containers import ChServer, PgServer, WorkDb

COMPANIES = {1: "FR", 2: "US", 3: "FR", 4: "US"}
PARIS_COMPANIES = (1, 2, 3, 4)
DUP_KEY = 99  # twice in the duplicated company table; no person works for company 99
LATE_COMPANY = 5  # a company added after the first apply


def chained_context(database: str) -> dict[str, object]:
    """The P1-S03 ClickHouse context of `people.skills`: the country of the person's company."""
    return {
        "columns": {"country": "j.`country`"},
        "join": f"LEFT JOIN `{database}`.`company` j ON j.`id` = s.`company_id`",
        "ch_context_dicts": [
            {
                "name": "country",
                "table": f"{database}.company",
                "key": "id",
                "attr": "country",
                "source_key": "company_id",
            }
        ],
    }


def people_rows(rng: random.Random) -> list[list[Any]]:
    """`[id, skills, company_id]`: "Paris" in every company, and one noise value per person."""
    rows: list[list[Any]] = [[i, "Paris", c] for i, c in enumerate(PARIS_COMPANIES, 1)]
    rows += [[100 + i, w, 1 + i % len(COMPANIES)] for i, w in enumerate(noise(rng, 30))]
    return rows


def create_tables(
    client: ChClient, database: str, people: list[list[Any]], *, duplicate: bool
) -> None:
    client.command(
        f"CREATE TABLE `{database}`.people (id UInt64, skills String, company_id UInt64) "
        "ENGINE = MergeTree ORDER BY id"
    )
    client.command(
        f"CREATE TABLE `{database}`.company (id UInt64, country String) "
        "ENGINE = MergeTree ORDER BY id"
    )
    client.insert("people", people, column_names=["id", "skills", "company_id"], database=database)
    companies: list[list[Any]] = [[c, country] for c, country in COMPANIES.items()]
    if duplicate:
        companies += [[DUP_KEY, "FR"], [DUP_KEY, "US"]]
    client.insert("company", companies, column_names=["id", "country"], database=database)


def groups_of(people: list[list[Any]], country_of: dict[int, str]) -> dict[tuple[str, str], int]:
    """(raw value, canonical context JSON) -> row count: the test's own `GROUP BY` of the people."""
    groups: dict[tuple[str, str], int] = {}
    for _, raw, company in people:
        key = (raw, canon({"country": country_of[company]}))
        groups[key] = groups.get(key, 0) + 1
    return groups


def paris_resolves(value_id: int, norm_value: str) -> str:
    """Paris is `resolved` in every context; the other values rotate through the states."""
    return "resolved" if norm_value == "paris" else cycle_state(value_id, norm_value)


def test_P1_S12_T04_same_value_in_companies_of_different_countries_gets_different_ids(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    people = people_rows(rng)
    database = new_name()
    with ch_world(
        refdb, src_ch, work_db, tmp_path,
        build=lambda c, d: create_tables(c, d, people, duplicate=False),
        table="people", database=database, context=chained_context(database),
    ) as w:  # fmt: skip
        plant(work_db, w.binding_id, groups_of(people, COMPANIES), state_of=paris_resolves)
        want = oracle(work_db, w.binding_id)
        w.apply_ok()

        got = read_atomic(w, "company_id", "people")
        rep = compare_atomic(got, want, lambda r: {"country": COMPANIES[r[2]]})
        assert_all_written(rep, want, len(people))
        # The point of the test, stated on its own: Paris in a French and in a US company.
        paris = {r[2]: (r[-2], r[-1]) for r in got if r[1] == "Paris"}
        assert set(paris) == set(PARIS_COMPANIES)
        assert paris[1] == paris[3] and paris[2] == paris[4], paris
        assert paris[1][0] is not None and paris[2][0] is not None, paris
        assert paris[1][0] != paris[2][0], f"FR and US got the same ID: {paris}"
        assert {s for _, s in paris.values()} == {"resolved"}
        assert_dictionary_loaded(w, len(want))


def test_P1_S12_T04_apply_reloads_the_chained_context_dictionaries(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Step 6. A company is added after the first apply; its people are not mapped while the
    context dictionary is stale, and are mapped after the next apply."""
    people = people_rows(rng)
    late = [[200, "Paris", LATE_COMPANY], [201, "Paris", LATE_COMPANY]]
    country_of = {**COMPANIES, LATE_COMPANY: "DE"}
    database = new_name()
    with ch_world(
        refdb, src_ch, work_db, tmp_path,
        build=lambda c, d: create_tables(c, d, people, duplicate=False),
        table="people", database=database, context=chained_context(database),
    ) as w:  # fmt: skip
        # stdwork knows the German Paris from the start; the source rows come later.
        plant(
            work_db, w.binding_id, groups_of([*people, *late], country_of),
            state_of=paris_resolves,
        )  # fmt: skip
        want = oracle(work_db, w.binding_id)
        w.apply_ok()
        rep = compare_atomic(
            read_atomic(w, "company_id", "people"), want, lambda r: {"country": country_of[r[2]]}
        )
        assert_all_written(rep, want, len(people))

        w.admin.insert(
            "company", [[LATE_COMPANY, "DE"]], column_names=["id", "country"], database=database
        )
        w.admin.insert(
            "people", late, column_names=["id", "skills", "company_id"], database=database
        )
        stale = [r for r in read_atomic(w, "company_id", "people") if r[0] in (200, 201)]
        assert [(r[-2], r[-1]) for r in stale] == [(None, None)] * 2, (
            f"the context dictionary was not stale: {stale}"
        )

        w.apply_ok()

        got = read_atomic(w, "company_id", "people")
        rep = compare_atomic(got, want, lambda r: {"country": country_of[r[2]]})
        assert_all_written(rep, want, len(people) + len(late))
        german = [r for r in got if r[0] in (200, 201)]
        assert {r[-2] for r in german} != {None}, f"the new company's Paris has no ID: {german}"


def test_P1_S12_T04_a_context_table_with_duplicate_keys_makes_its_values_ambiguous(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    people = people_rows(rng)
    database = new_name()
    with ch_world(
        refdb, src_ch, work_db, tmp_path,
        build=lambda c, d: create_tables(c, d, people, duplicate=True),
        table="people", database=database, context=chained_context(database),
    ) as w:  # fmt: skip
        stored = work_rows(
            work_db,
            "SELECT context FROM work.source_binding WHERE binding_id = %s",
            [w.binding_id],
        )[0]["context"]
        assert "ch_context_dicts" not in stored, f"the ALIAS context was kept: {stored}"
        assert w.count("company", "WHERE id =", str(DUP_KEY)) == 2, "no duplicate key"

        plant(work_db, w.binding_id, groups_of(people, COMPANIES), state_of=paris_resolves)
        w.apply_ok()

        paris = [r for r in read_atomic(w, "company_id", "people") if r[1] == "Paris"]
        assert len(paris) == len(PARIS_COMPANIES)
        assert [(r[-2], r[-1]) for r in paris] == [(None, "ambiguous")] * len(PARIS_COMPANIES), (
            f"Paris depends on the context, which is dropped: {paris}"
        )
