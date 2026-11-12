"""P1-S12 contract test T05: multi-value bindings (20-phase-1.md P1-S12 and P1-S08; design.md D15).

A native `Array(String)` column gets `Array(UInt64)` and `Array(String)` ALIAS columns: one element
per element of the array, the ID `0` where there is none, the status of each element. A JSON-array
`String` column gets the same arrays keyed by the whole cell: one element per part in cell order,
the ID `0` for a part that is not `resolved`, the status array of the same length; a cell that
could not be split (`unclear`) gets an empty ID array and the status array `['needs_review']`
(the same target mapping as PostgreSQL, 20-phase-1.md P1-S09 step 2 and T05).
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import psycopg
from clickhouse_connect.driver.client import Client as ChClient
from p1_s04_world import noise
from p1_s09_world import STATUS_OF_STATE, oracle
from p1_s12_world import (
    COL,
    ID_COL,
    NO_CONTEXT,
    NO_CONTEXT_HASH,
    STATUS_COL,
    ChWorld,
    assert_dictionary_loaded,
    ch_world,
    map_content,
    plant,
)
from support.containers import ChServer, PgServer, WorkDb

PART_STATES = (
    "resolved",
    "resolved",
    "needs_review",
    "resolved",
    "ambiguous",
    "unresolved",
    "invalid",
    "resolved",
    "needs_review",
    "resolved",
)
UNCLEAR = ['[["a"], "b"]', "not json [", '{"a": 1}', '[1, {"x": 2}]']
ROWS = 150


def entity_of(value_id: int) -> int:
    return 20_000 + value_id


def read_arrays(w: ChWorld) -> list[tuple[int, Any, list[int], list[str]]]:
    columns = ", ".join(["id", COL, ID_COL, STATUS_COL])
    rows = w.rows(w.sql("SELECT", columns, "FROM", w.table(), "ORDER BY id"))
    return [(r[0], r[1], list(r[2]), list(r[3])) for r in rows]


def test_P1_S12_T05_native_array_binding_gives_arrays_equal_to_the_oracle(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    base = noise(rng, len(PART_STATES))
    spellings = [(p, p.upper(), f"  {p} ") for p in base]
    arrays = [
        [rng.choice(rng.choice(spellings)) for _ in range(rng.randint(0, 4))] for _ in range(ROWS)
    ]
    arrays += [[], [base[0]], [base[0], base[0]]]  # an empty array and a repeated element

    def build(client: ChClient, database: str) -> None:
        client.command(
            f"CREATE TABLE `{database}`.t (id UInt64, skills Array(String)) "
            "ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            "t", [[i, a] for i, a in enumerate(arrays, 1)], column_names=["id", "skills"],
            database=database,
        )  # fmt: skip

    groups: dict[tuple[str, str], int] = {}
    for array in arrays:
        for element in array:
            key = (element, NO_CONTEXT)
            groups[key] = groups.get(key, 0) + 1
    with ch_world(refdb, src_ch, work_db, tmp_path, build=build, fmt="native_array") as w:
        by_norm = dict(zip(base, PART_STATES, strict=True))
        plant(work_db, w.binding_id, groups, state_of=lambda _, n: by_norm[n], entity_of=entity_of)
        want = oracle(work_db, w.binding_id)
        assert {s for _, s in want.values()} == {STATUS_OF_STATE[s] for s in PART_STATES}
        w.apply_ok()

        got = read_arrays(w)
        assert len(got) == len(arrays)
        wrong = []
        for (rid, array, ids, statuses), source in zip(got, arrays, strict=True):
            exp_ids = [want[(x, NO_CONTEXT)][0] or 0 for x in source]
            exp_status = [want[(x, NO_CONTEXT)][1] for x in source]
            if array != source or (ids, statuses) != (exp_ids, exp_status):
                wrong.append(
                    f"row {rid} {source}: got {(ids, statuses)}, want {(exp_ids, exp_status)}"
                )
        assert not wrong, f"{len(wrong)} wrong rows, first: {wrong[:3]}"
        assert any(0 in ids for _, _, ids, _ in got), "no element without an ID in the fixture"
        assert any(ids and all(ids) for _, _, ids, _ in got), "no array of resolved elements"
        assert ([], []) in [(ids, st) for _, _, ids, st in got], "no empty array in the fixture"
        assert_dictionary_loaded(w, len(want))


def test_P1_S12_T05_json_array_binding_gives_arrays_equal_to_the_oracle(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    base = noise(rng, len(PART_STATES))
    cells = [json.dumps(rng.choices(base, k=rng.randint(1, 4))) for _ in range(ROWS - 8)]
    cells += UNCLEAR * 2

    def build(client: ChClient, database: str) -> None:
        client.command(
            f"CREATE TABLE `{database}`.t (id UInt64, skills String) ENGINE = MergeTree ORDER BY id"
        )
        client.insert(
            "t", [[i, c] for i, c in enumerate(cells, 1)], column_names=["id", "skills"],
            database=database,
        )  # fmt: skip

    state = dict(zip(base, PART_STATES, strict=True))
    with ch_world(refdb, src_ch, work_db, tmp_path, build=build, fmt="json_array") as w:
        value_ids = plant(
            work_db, w.binding_id, {(p, NO_CONTEXT): 1 for p in base},
            state_of=lambda _, n: state[n], entity_of=entity_of, variants=False,
        )  # fmt: skip
        part_id = {p: value_ids[(p, NO_CONTEXT)] for p in base}
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO work.raw_cell (binding_id, raw_cell, context_hash, part_value_ids, "
                "split_status, occurrences) VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (
                        w.binding_id, c, NO_CONTEXT_HASH,
                        [] if c in UNCLEAR else [part_id[p] for p in json.loads(c)],
                        "unclear" if c in UNCLEAR else "ok", cells.count(c),
                    )
                    for c in dict.fromkeys(cells)
                ],
            )  # fmt: skip
        w.apply_ok()

        def expected(cell: str) -> tuple[list[int], list[str]]:
            if cell in UNCLEAR:
                return [], ["needs_review"]
            parts = json.loads(cell)
            return (
                [entity_of(part_id[p]) if state[p] == "resolved" else 0 for p in parts],
                [STATUS_OF_STATE[state[p]] for p in parts],
            )

        got = read_arrays(w)
        assert len(got) == len(cells)
        wrong = [
            f"row {rid} {cell!r}: got {(ids, statuses)}, want {expected(cell)}"
            for rid, cell, ids, statuses in got
            if (ids, statuses) != expected(cell)
        ]
        assert not wrong, f"{len(wrong)} wrong rows, first: {wrong[:3]}"
        assert any(0 in ids for _, _, ids, _ in got), "no part without an ID in the fixture"
        assert [c for _, c, ids, st in got if ids == [] and st == ["needs_review"]] == [
            c for c in cells if c in UNCLEAR
        ], "the unclear cells are not exactly the rows with an empty ID array"
        assert len(map_content(w)) == len(set(cells))
        assert_dictionary_loaded(w, len(set(cells)))
