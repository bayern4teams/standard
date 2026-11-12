"""P1-S09 contract test T05: multi-value columns (20-phase-1.md P1-S09; design.md D15).

A JSON-array column gets `<col>_std_id bigint[]` and `<col>_std_status text[]`: one element per
part in cell order, the ID NULL for a part that is not `resolved`, the status array of the same
length. A cell that could not be split ("unclear") gets an empty ID array and the status array
`{needs_review}`. The test plants the parts and the raw cells in stdwork and compares every row
with its own calculation from the current mappings of the parts.
"""

from __future__ import annotations

import contextlib
import json
import random
from collections.abc import Iterator
from pathlib import Path

import psycopg
from p1_s04_world import PG_NAME, make_env, noise, pg_run
from p1_s08_world import prepare
from p1_s09_world import (
    STATUS_OF_STATE,
    World,
    dba_script,
    hash_json,
    mapping_rows,
    new_event,
    open_source,
    scalar,
)
from psycopg.rows import dict_row
from support.containers import PgServer, WorkDb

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
ROWS = 120
NO_CONTEXT_HASH = hash_json("{}")


@contextlib.contextmanager
def cells_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[World, list[str], dict[str, tuple[list[int], str]]]]:
    """`public.t (id, skills)` with JSON-array cells over ten part values (one state each), and a
    few cells that are not valid arrays of strings. Returns the world, the cell of every row and
    the planted `raw_cell` (cell -> part value IDs, split status)."""
    parts = noise(rng, len(PART_STATES))
    cells = [json.dumps(rng.choices(parts, k=rng.randint(1, 4))) for _ in range(ROWS - 8)]
    cells += UNCLEAR * 2
    planted: dict[str, tuple[list[int], str]] = {}
    for cell in cells:
        ok = cell not in UNCLEAR
        planted[cell] = (
            [parts.index(p) + 1 for p in json.loads(cell)] if ok else [],
            "ok" if ok else "unclear",
        )
    with contextlib.ExitStack() as stack:
        db, login = open_source(stack, src_pg, "W")
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        with (
            psycopg.connect(db.admin_url(db.database), autocommit=True) as conn,
            conn.cursor() as cur,
        ):
            cur.executemany("INSERT INTO public.t VALUES (%s, %s)", list(enumerate(cells, 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", "W", fmt="json_array")
        dba_script(env, db, work_db, binding_id, login)

        event_id = new_event(work_db, binding_id)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO work.observed_value (value_id, binding_id, norm_value, context, "
                "context_hash, display_value, occurrences) OVERRIDING SYSTEM VALUE "
                "VALUES (%s, %s, %s, '{}'::jsonb, %s, %s, 1)",
                [(i, binding_id, p, NO_CONTEXT_HASH, p) for i, p in enumerate(parts, 1)],
            )
            for i, state in enumerate(PART_STATES, 1):
                entity = 20_000 + i if state == "resolved" else None
                cur.executemany(
                    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, "
                    "method, tier, ref_fingerprint, event_id, valid_from, valid_to) "
                    "VALUES (%s, %s, %s, %s, 'tier0.alias', 0, 'p1s09', %s, %s::timestamptz, "
                    "%s::timestamptz)",
                    mapping_rows(i, state, entity, event_id),
                )
            cur.executemany(
                "INSERT INTO work.raw_cell (binding_id, raw_cell, context_hash, part_value_ids, "
                "split_status, occurrences) VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (binding_id, c, NO_CONTEXT_HASH, ids, status, cells.count(c))
                    for c, (ids, status) in planted.items()
                ],
            )
        yield World(db, env, work_db, binding_id, False, None), cells, planted


def expected_cell(
    cell: str, planted: dict[str, tuple[list[int], str]], current: dict[int, tuple[str, int | None]]
) -> tuple[list[int | None], list[str]]:
    """The two arrays of a cell by the plan: one element per part, the ID only for `resolved`;
    an unclear cell has no IDs and the one status `needs_review`."""
    ids, split = planted[cell]
    if split == "unclear":
        return [], ["needs_review"]
    return (
        [current[v][1] if current[v][0] == "resolved" else None for v in ids],
        [STATUS_OF_STATE[current[v][0]] for v in ids],
    )


def test_P1_S09_T05_a_json_array_column_gets_id_and_status_arrays(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with cells_world(refdb, src_pg, work_db, tmp_path, rng) as (w, cells, planted):
        with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as conn:
            current = {
                r["value_id"]: (r["state"], r["entity_id"])
                for r in conn.execute(
                    "SELECT m.value_id, m.state, m.entity_id FROM work.value_mapping m "
                    "JOIN work.observed_value v USING (value_id) "
                    "WHERE v.binding_id = %s AND m.valid_to IS NULL",
                    [w.binding_id],
                ).fetchall()
            }
        assert {s for s, _ in current.values()} == set(PART_STATES), current

        w.apply_ok()

        with psycopg.connect(w.db.admin_url(w.db.database), autocommit=True) as conn:
            got = conn.execute(
                "SELECT id, skills, skills_std_id, skills_std_status FROM public.t ORDER BY id"
            ).fetchall()
        assert len(got) == ROWS
        wrong = []
        for rid, cell, ids, statuses in got:
            want = expected_cell(cell, planted, current)
            if (ids, statuses) != want:
                wrong.append(f"id {rid} cell {cell!r}: got {(ids, statuses)}, want {want}")
        assert not wrong, f"{len(wrong)} wrong rows, first: {wrong[:3]}"
        # The fixture really covers the cases: a NULL inside an ID array, an empty array.
        assert any(None in ids for _, _, ids, _ in got if ids), "no row has an unresolved part"
        assert [c for _, c, ids, st in got if ids == [] and st == ["needs_review"]] == [
            c for c in cells if c in UNCLEAR
        ], "the unclear cells are not exactly the rows with an empty ID array"
        assert scalar(w.db, "SELECT count(*) FROM public.t WHERE skills_std_status IS NULL") == 0, (
            "a row has no status array"
        )
        assert (
            scalar(
                w.db,
                "SELECT count(*) FROM public.t "
                "WHERE cardinality(skills_std_status) <> cardinality(skills_std_id) "
                "AND cardinality(skills_std_id) > 0",
            )
            == 0
        ), "an ID array and its status array differ in length"
