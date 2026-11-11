"""P1-S02 defect test: a value longer than a PostgreSQL btree key (about 2.7 KB) must not stop a
run (20-phase-1.md P1-S02 "Upsert"; evidence/P1-S02/progress.md, reading 7; owner-approved fix:
hash-based unique keys).

Each test streams a small PostgreSQL source table whose cells hold a 10 KB value twice and a second
10 KB value that differs from it only in its last character, twice in a row. The keys of
`work.observed_value`, `work.raw_variant` and `work.raw_cell` must still tell the two values apart
(no false merge) and still merge the repeated one (within a run and across runs). Expected values
come from the test's own rows (see p1_s02_helpers.expected). `standard.*` is imported inside the
test bodies (03 §2).
"""

from __future__ import annotations

import random
import string

import pytest
from p1_s02_helpers import (
    Case,
    Entry,
    Run,
    _rows,
    expected,
    make_binding,
    pg_database,
    pg_load,
    read_cells,
    read_values,
    read_variants,
)
from support.containers import PgServer, WorkDb

LONG = 10 * 1024  # characters = bytes (ASCII); the btree limit is 2,704 bytes per index row


def _long_pair(r: random.Random) -> tuple[str, str]:
    """Two 10 KB values that differ only in the last character. Random letters and digits, so the
    index row cannot be compressed under the limit."""
    a = "".join(r.choice(string.ascii_lowercase + string.digits) for _ in range(LONG - 1))
    return a + "x", a + "y"


def _stream_twice_and_check(src_pg: PgServer, work_db: WorkDb, case: Case) -> None:
    from standard.norm import norm_value  # inside the function: 03 §2

    with pg_database(src_pg) as db:
        pg_load(db, case)
        run = Run("postgres", case, make_binding(work_db, case, "postgres", "public"), work_db, db)
        exp = expected(case, run.contexts())
        for attempt in (1, 2):  # the second run goes through the ON CONFLICT path of every key
            run.stream()
            values = read_values(work_db, run.binding_id)  # asserts one row per key itself
            assert {k: v["occurrences"] for k, v in values.items()} == dict(exp.values), (
                f"run {attempt}: observed_value differs from the test's own rows"
            )
            for query, want in (
                ("SELECT count(*) AS n FROM work.raw_variant WHERE binding_id = %s", exp.variants),
                ("SELECT count(*) AS n FROM work.raw_cell WHERE binding_id = %s", exp.cells),
            ):
                n = _rows(work_db, query, run.binding_id)[0]["n"]
                assert n == len(want), f"run {attempt}: {n} rows, want {len(want)}: {query}"
            variants = read_variants(work_db, run.binding_id)
            assert {k: v["occurrences"] for k, v in variants.items()} == dict(exp.variants), (
                f"run {attempt}: raw_variant differs from the test's own rows"
            )
            for (raw, h), row in variants.items():
                assert row["value_id"] == values[(norm_value(raw), h)]["value_id"], (
                    f"run {attempt}: a raw_variant points at the wrong observed_value"
                )
            cells = read_cells(work_db, run.binding_id)
            got = {
                k: [c["split_status"], c["part_value_ids"], c["occurrences"]]
                for k, c in cells.items()
            }
            want_cells = {
                (raw, h): [status, [values[(nv, h)]["value_id"] for nv in norms], n]
                for (raw, h), (status, norms, n) in exp.cells.items()
            }
            assert got == want_cells, f"run {attempt}: raw_cell differs from the test's own rows"


def test_P1_S02_long_atomic_values_are_kept_apart_and_merged(
    src_pg: PgServer, work_db: WorkDb, rng: random.Random
) -> None:
    a, b = _long_pair(rng)
    case = Case("atomic", None, False)
    case.entries = [Entry(i, v, "de", None, [v]) for i, v in enumerate([a, a, b], start=1)]
    exp = expected(case, {e.id: {"country": "de"} for e in case.entries})
    # The test's own input: two distinct values, the first twice.
    assert sorted(exp.values.values()) == [1, 2] and sorted(exp.variants.values()) == [1, 2]

    _stream_twice_and_check(src_pg, work_db, case)


@pytest.mark.parametrize("fmt", ["delimited", "json_array"])
def test_P1_S02_long_multi_value_cells_are_kept_apart_and_merged(
    fmt: str, src_pg: PgServer, work_db: WorkDb, rng: random.Random
) -> None:
    a, b = _long_pair(rng)
    cell = "{}|short" if fmt == "delimited" else '["{}","short"]'
    case = Case(fmt, "|" if fmt == "delimited" else None, False)
    case.entries = [
        Entry(i, cell.format(v), "de", None, [v, "short"]) for i, v in enumerate([a, a, b], start=1)
    ]
    exp = expected(case, {e.id: {"country": "de"} for e in case.entries})
    # The test's own input: two distinct long cells (the first twice), three distinct parts.
    assert sorted(n for _, _, n in exp.cells.values()) == [1, 2]
    assert sorted(exp.values.values()) == [1, 2, 3]

    _stream_twice_and_check(src_pg, work_db, case)
