"""P1-S02 contract tests T01, T02, T04: what the distinct-value stream writes (20-phase-1.md
P1-S02; design.md D9, D12, D15).

Every test streams a generated source table (PostgreSQL 16.15 or ClickHouse 26.8.2.7) into its own
`work_db` through `standard.values.stream.stream_binding(work, source, binding_id)` and reads
`work.observed_value`, `work.raw_variant` and `work.raw_cell` with its own SQL. Expected values come
from the generator and the test's own SELECT of the fixture table (see p1_s02_helpers).

Owner answers that bind these tests (PHASE1_QUESTIONS.md): P1-Q2 (a), the ClickHouse stream turns
NULL context into '' (one unit), PostgreSQL keeps JSON null.
`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import random
import time
from typing import Any

import pytest
from p1_s02_helpers import (
    Exp,
    Key,
    ctx_hash,
    expected,
    prepared,
    read_cells,
    read_values,
    read_variants,
)
from support.containers import WorkDb
from support.evidence import save_json

# (source kind, value_format, context from a joined table)
CASES = [
    ("postgres", "atomic", True),
    ("postgres", "json_array", False),
    ("postgres", "delimited", False),
    ("postgres", "native_array", False),
    ("clickhouse", "atomic", False),
    ("clickhouse", "native_array", False),
    ("clickhouse", "delimited", False),
]
IDS = [f"{k[:2]}-{f}{'-join' if j else ''}" for k, f, j in CASES]


def _check_cells(work_db: WorkDb, binding_id: int, multi: bool, exp: Exp) -> None:
    """raw_cell: one row per distinct (raw cell, context) of a multi-value binding, with the part
    value_ids in order and the status (plan: Upsert step 4; D9, D15)."""
    cells = read_cells(work_db, binding_id)
    if not multi:
        assert cells == {}, f"raw_cell rows for a binding that is not multi-value: {len(cells)}"
        return
    assert set(cells) == set(exp.cells), "raw_cell keys differ from the test's own cells"
    values = read_values(work_db, binding_id)
    for key, (status, norms, n) in exp.cells.items():
        row = cells[key]
        assert row["split_status"] == status, f"{key[0]!r}: split_status {row['split_status']!r}"
        assert row["occurrences"] == n, f"{key[0]!r}: occurrences {row['occurrences']}, want {n}"
        want_ids = [values[(nv, key[1])]["value_id"] for nv in norms] if status == "ok" else []
        assert row["part_value_ids"] == want_ids, f"{key[0]!r}: part_value_ids in the wrong order"


@pytest.mark.parametrize(("kind", "fmt", "join"), CASES, ids=IDS)
def test_P1_S02_T01_one_observed_value_per_distinct_norm_value_and_context(
    request: pytest.FixtureRequest,
    kind: str,
    fmt: str,
    join: bool,
    work_db: WorkDb,
    rng: random.Random,
) -> None:
    with prepared(request, kind, fmt, join, rng, work_db) as run:
        contexts = run.contexts()  # the test's own full SELECT of the fixture table
        exp = expected(run.case, contexts)
        raw_spellings = sum(len(s) for s in exp.spellings.values())
        assert raw_spellings > len(exp.values), "fixture has no duplicates differing in case/space"
        run.stream()
        got = read_values(work_db, run.binding_id)
        assert len(got) == len(exp.values), f"{len(got)} observed values, want {len(exp.values)}"
        assert set(got) == set(exp.values), "(norm_value, context_hash) pairs differ"
        by_hash = {ctx_hash(c): c for c in contexts.values()}
        for (norm, h), row in got.items():
            assert row["context"] == by_hash[h], f"{norm!r}: stored context differs from its hash"
            assert row["display_value"] in exp.spellings[(norm, h)], f"{norm!r}: display_value"
            assert row["first_seen"] is not None and row["last_seen"] is not None
        _check_cells(work_db, run.binding_id, run.case.multi, exp)
        save_json(
            f"t01_{IDS[CASES.index((kind, fmt, join))]}",
            {"rows": len(contexts), "distinct": len(got), "cells": len(exp.cells)},
        )


@pytest.mark.parametrize(("kind", "fmt", "join"), CASES, ids=IDS)
def test_P1_S02_T02_raw_variant_occurrences_equal_the_group_by_counts(
    request: pytest.FixtureRequest,
    kind: str,
    fmt: str,
    join: bool,
    work_db: WorkDb,
    rng: random.Random,
) -> None:
    with prepared(request, kind, fmt, join, rng, work_db) as run:
        exp = expected(run.case, run.contexts())
        run.stream()
        values = read_values(work_db, run.binding_id)
        variants = read_variants(work_db, run.binding_id)
        assert {k: v["occurrences"] for k, v in variants.items()} == dict(exp.variants)
        by_id = {v["value_id"]: k for k, v in values.items()}
        from standard.norm import norm_value

        for (raw, h), row in variants.items():
            assert by_id[row["value_id"]] == (norm_value(raw), h), f"{raw!r}: wrong value_id"
        # observed_value.occurrences is the sum over the raw spellings of its value
        assert {k: v["occurrences"] for k, v in values.items()} == dict(exp.values)


def _snapshot(work_db: WorkDb, binding_id: int) -> tuple[Any, Any, Any]:
    return (
        read_values(work_db, binding_id),
        read_variants(work_db, binding_id),
        read_cells(work_db, binding_id),
    )


def _occ(rows: dict[Key, dict[str, Any]]) -> dict[Key, int]:
    return {k: r["occurrences"] for k, r in rows.items()}


@pytest.mark.parametrize(
    ("kind", "fmt"),
    [("postgres", "atomic"), ("postgres", "json_array"), ("clickhouse", "atomic")],
    ids=["pg-atomic", "pg-json_array", "ch-atomic"],
)
def test_P1_S02_T04_second_stream_keeps_occurrences_and_deleted_rows_reduce_them(
    request: pytest.FixtureRequest,
    kind: str,
    fmt: str,
    work_db: WorkDb,
    rng: random.Random,
) -> None:
    with prepared(request, kind, fmt, False, rng, work_db) as run:
        run.stream()
        v1, r1, c1 = _snapshot(work_db, run.binding_id)
        time.sleep(0.05)
        run.stream()
        v2, r2, c2 = _snapshot(work_db, run.binding_id)
        # unchanged table: no occurrences change, no row appears, the ids stay, last_seen moves
        assert (_occ(v2), _occ(r2), _occ(c2)) == (_occ(v1), _occ(r1), _occ(c1))
        assert {k: v["value_id"] for k, v in v2.items()} == {
            k: v["value_id"] for k, v in v1.items()
        }
        assert all(v2[k]["first_seen"] == v1[k]["first_seen"] for k in v1)
        assert all(v2[k]["last_seen"] > v1[k]["last_seen"] for k in v1), "last_seen did not move"

        # delete rows: every row of the rarest value, and a random tenth of the others
        contexts = run.contexts()
        exp1 = expected(run.case, contexts)
        victim = min(exp1.values, key=lambda k: (exp1.values[k], k))
        by_id = {e.id: e for e in run.case.entries}
        from standard.norm import norm_value

        doomed = {
            i
            for i, c in contexts.items()
            if any((norm_value(p), ctx_hash(c)) == victim for p in by_id[i].parts or [])
        }
        doomed |= {i for i in contexts if rng.random() < 0.1}
        run.delete(sorted(doomed))
        alive = run.contexts()
        assert len(alive) == len(contexts) - len(doomed)
        exp = expected(run.case, alive)
        assert exp.values[victim] == 0, "fixture: the rarest value is still in the table"
        assert any(0 < exp.values[k] < exp1.values[k] for k in exp1.values), "no partial decrease"

        run.stream()
        v3, r3, c3 = _snapshot(work_db, run.binding_id)
        assert set(v3) == set(v1), "observed_value rows were added or deleted"
        assert set(r3) == set(r1) and set(c3) == set(c1), "variant or cell rows changed"
        assert _occ(v3) == {k: exp.values[k] for k in v1}, "observed_value.occurrences"
        assert _occ(r3) == {k: exp.variants[k] for k in r1}, "raw_variant.occurrences"
        assert _occ(c3) == {k: (exp.cells[k][2] if k in exp.cells else 0) for k in c1}
        assert v3[victim]["occurrences"] == 0
        assert {k: v["value_id"] for k, v in v3.items()} == {
            k: v["value_id"] for k, v in v1.items()
        }
        save_json(f"t04_{kind}_{fmt}", {"deleted_rows": len(doomed), "values": len(v3)})
