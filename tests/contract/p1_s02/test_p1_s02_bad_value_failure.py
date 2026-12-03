"""P1-S02 round 2 (owner decision of 2026-12-03, decision-log #284 row; RT-1/RT-2 of
evidence/P1-S02/REDTEAM.md): a cell or value that PostgreSQL or ClickHouse cannot store (a real
NUL byte, a lone surrogate like \\ud800, an untranslatable context) fails ONLY that value: the
value is marked failed, the rest of the column loads, and `stream_binding` returns normally.

The owner text names no marker mechanism. The tests read the one recommended in
evidence/P1-S02/progress.md (open item for the owner's eye): stdwork 0019 widens the
`work.raw_cell.split_status` CHECK to ('ok','unclear','failed') for whole-cell failures and adds
`work.raw_variant.save_status` ('ok' | 'failed', default 'ok') for value- and context-level
failures. Everything else asserted is behavior any compliant implementation shows: the run
returns, the good values are present with their own counts, the bad one is present and marked
failed, and nothing is half-written per value (the 0018 referential rules still hold after a
partial failure, and a second clean run marks nothing new).

Text PostgreSQL cannot store (a real NUL, a lone surrogate) cannot be the key of a marker row
either: a failed `raw_variant` row is therefore identified by its queryable `context_hash` and by
substrings of the original value ("Ru" ... "st"), not by its exact spelling — any escaping,
percent-encoding or placeholder representation passes. A whole-cell failure (RT-1) has no such
problem: the JSON source text itself is plain ASCII and is the `raw_cell` key verbatim.

Real containers through the locked fixtures; expected values come from the fixtures' own rows
(L2); `standard.*` is imported inside the functions (03 §2); no mocks (03 §4).
"""

from __future__ import annotations

import contextlib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from p1_s02_helpers import (
    Case,
    Entry,
    Key,
    Run,
    ch_client,
    ch_database,
    chq,
    ctx_hash,
    make_binding,
    pg_database,
    pg_load,
    read_cells,
    read_values,
    read_variants,
)
from support.containers import ChServer, PgServer, WorkDb

# The hostile inputs, spelled from RT-1/RT-2 of evidence/P1-S02/REDTEAM.md.
NUL_VALUE = "Ru\x00st"  # a real NUL byte, only ever sent to ClickHouse
NUL_CTX = "D\x00E"
# The source cell texts themselves are plain ASCII; only their JSON-decoded part is unstorable
# (a NUL byte / a lone surrogate), so they are valid raw_cell keys verbatim.
BAD_NUL_CELL = r'["a\u0000b"]'
BAD_SUR_CELL = r'["\ud800"]'

# The 0018 referential rules, stated as queries (they hold regardless of who enforces them).
VARIANTS_OUTSIDE_OWN_VALUES = (
    "SELECT count(*) FROM work.raw_variant rv LEFT JOIN work.observed_value o "
    "ON o.value_id = rv.value_id AND o.binding_id = rv.binding_id "
    "WHERE rv.binding_id = %s AND o.value_id IS NULL"
)
OK_CELL_PARTS_MISSING = (
    "SELECT count(*) FROM work.raw_cell c "
    "CROSS JOIN LATERAL unnest(c.part_value_ids) AS p(pid) "
    "LEFT JOIN work.observed_value o ON o.value_id = p.pid "
    "WHERE c.binding_id = %s AND c.split_status = 'ok' AND o.value_id IS NULL"
)


@dataclass
class Expect:
    """What the fixture's own rows say the state after the failed run must be."""

    values: dict[Key, int]  # ok observed_value rows: (norm, hash) -> occurrences
    variants: dict[Key, int]  # ok raw_variant rows (save_status = 'ok') -> occurrences
    cells: dict[Key, tuple[str, list[str], int]] = field(default_factory=dict)
    # ok/unclear raw_cell rows: (raw cell, hash) -> (split_status, norms of parts, occurrences)
    failed_cells: dict[Key, int] = field(default_factory=dict)  # split_status = 'failed'
    failed_variant_hashes: dict[str, int] = field(default_factory=dict)  # hash -> row count
    failed_variant_parts: tuple[str, ...] = ()  # every failed raw_value must contain these


# --------------------------------------------------------------------------- scenarios


@contextlib.contextmanager
def _rt1(request: pytest.FixtureRequest, work_db: WorkDb) -> Iterator[tuple[Run, Expect]]:
    """RT-1 (PostgreSQL, json_array): two cells whose only part PostgreSQL cannot store, next to
    good cells and one unclear cell in the same column."""
    from standard.norm import norm_value  # inside the function: 03 §2

    spg: PgServer = request.getfixturevalue("src_pg")
    rows: list[tuple[str, str | None]] = [
        ('["good one"]', "de"),
        (BAD_NUL_CELL, "de"),
        (BAD_SUR_CELL, "us"),
        ('["good one", "two"]', "de"),
        ('["three"]', None),
        ('{"a":1}', "fr"),
    ]
    case = Case("json_array", None, False)
    case.entries = [Entry(i, cell, country, None, []) for i, (cell, country) in enumerate(rows, 1)]
    h = {c: ctx_hash({"country": c}) for c in ("de", "us", None, "fr")}
    with pg_database(spg) as db:
        pg_load(db, case)
        run = Run("postgres", case, make_binding(work_db, case, "postgres", "public"), work_db, db)
        run.stream()  # RT-1: the run must return, not raise, for this fixture
        yield (
            run,
            Expect(
                values={
                    (norm_value("good one"), h["de"]): 2,
                    (norm_value("two"), h["de"]): 1,
                    (norm_value("three"), h[None]): 1,
                },
                variants={
                    ("good one", h["de"]): 2,
                    ("two", h["de"]): 1,
                    ("three", h[None]): 1,
                },
                cells={
                    ('["good one"]', h["de"]): ("ok", [norm_value("good one")], 1),
                    ('["good one", "two"]', h["de"]): (
                        "ok",
                        [norm_value("good one"), norm_value("two")],
                        1,
                    ),
                    ('["three"]', h[None]): ("ok", [norm_value("three")], 1),
                    ('{"a":1}', h["fr"]): ("unclear", [], 1),
                },
                failed_cells={(BAD_NUL_CELL, h["de"]): 1, (BAD_SUR_CELL, h["us"]): 1},
            ),
        )


@contextlib.contextmanager
def _rt2_nul_value(request: pytest.FixtureRequest, work_db: WorkDb) -> Iterator[tuple[Run, Expect]]:
    """RT-2 (ClickHouse, atomic): a clean run, then a String value with a real NUL byte."""
    from standard.norm import norm_value  # inside the function: 03 §2

    sch: ChServer = request.getfixturevalue("src_ch")
    case = Case("atomic", None, False)
    with ch_database(sch) as db:
        client = ch_client(db)
        try:
            client.command(
                f"CREATE TABLE {chq(db.database)}.t (id UInt64, v Nullable(String), "
                "country Nullable(String)) ENGINE = MergeTree ORDER BY id"
            )
            client.insert(
                "t",
                [[1, "Python", "DE"], [2, "SQL", "DE"]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
        finally:
            client.close()
        run = Run(
            "clickhouse",
            case,
            make_binding(work_db, case, "clickhouse", db.database),
            work_db,
            db,
        )
        run.stream()  # the clean first run of RT-2 (worked before the fix, must keep working)
        h_de = ctx_hash({"country": "DE"})
        values = read_values(work_db, run.binding_id)
        assert values[(norm_value("Python"), h_de)]["occurrences"] == 1
        assert values[(norm_value("SQL"), h_de)]["occurrences"] == 1
        client = ch_client(db)
        try:
            client.insert(
                "t",
                [[3, NUL_VALUE, "DE"]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
        finally:
            client.close()
        run.stream()  # RT-2: this run must fail only the value with the NUL byte
        yield (
            run,
            Expect(
                values={(norm_value("Python"), h_de): 1, (norm_value("SQL"), h_de): 1},
                variants={("Python", h_de): 1, ("SQL", h_de): 1},
                failed_variant_hashes={h_de: 1},
                failed_variant_parts=("Ru", "st"),
            ),
        )


@contextlib.contextmanager
def _rt2_nul_context(
    request: pytest.FixtureRequest, work_db: WorkDb
) -> Iterator[tuple[Run, Expect]]:
    """RT-2, second fixture: the NUL byte sits in a CONTEXT column (untranslatable context)."""
    from standard.norm import norm_value  # inside the function: 03 §2

    sch: ChServer = request.getfixturevalue("src_ch")
    case = Case("atomic", None, False)
    with ch_database(sch) as db:
        client = ch_client(db)
        try:
            client.command(
                f"CREATE TABLE {chq(db.database)}.t (id UInt64, v Nullable(String), "
                "country Nullable(String)) ENGINE = MergeTree ORDER BY id"
            )
            client.insert(
                "t",
                [[1, "Python", "DE"], [2, "ok", NUL_CTX]],
                column_names=["id", "v", "country"],
                database=db.database,
            )
        finally:
            client.close()
        run = Run(
            "clickhouse",
            case,
            make_binding(work_db, case, "clickhouse", db.database),
            work_db,
            db,
        )
        run.stream()  # the pair (ok, D<NUL>E) must fail alone; Python/DE must load
        yield (
            run,
            Expect(
                values={(norm_value("Python"), ctx_hash({"country": "DE"})): 1},
                variants={("Python", ctx_hash({"country": "DE"})): 1},
                failed_variant_hashes={ctx_hash({"country": NUL_CTX}): 1},
                failed_variant_parts=("ok",),
            ),
        )


SCENARIOS = {
    "rt1-bad-json-cells": _rt1,
    "rt2-nul-value": _rt2_nul_value,
    "rt2-nul-context": _rt2_nul_context,
}

# --------------------------------------------------------------------------- reading the markers


def _failed_variants(work_db: WorkDb, binding_id: int) -> list[tuple[str, str, int]]:
    """(raw_value, context_hash, occurrences) of the raw_variant rows marked failed (0019)."""
    with psycopg.connect(work_db.admin_url()) as conn:
        return conn.execute(
            "SELECT raw_value, context_hash, occurrences FROM work.raw_variant "
            "WHERE binding_id = %s AND save_status = 'failed' "
            "ORDER BY context_hash, raw_value",
            [binding_id],
        ).fetchall()


def _failed_cells(work_db: WorkDb, binding_id: int) -> list[tuple[str, str]]:
    """(raw_cell, context_hash) of the raw_cell rows marked failed (0019's widened CHECK)."""
    with psycopg.connect(work_db.admin_url()) as conn:
        return conn.execute(
            "SELECT raw_cell, context_hash FROM work.raw_cell "
            "WHERE binding_id = %s AND split_status = 'failed' "
            "ORDER BY context_hash, raw_cell",
            [binding_id],
        ).fetchall()


def _state(
    work_db: WorkDb, binding_id: int
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """The stored state of the binding without timestamps: counts, marker statuses, part ids."""
    with psycopg.connect(work_db.admin_url()) as conn:
        values = conn.execute(
            "SELECT norm_value, context_hash, occurrences FROM work.observed_value "
            "WHERE binding_id = %s ORDER BY 1, 2",
            [binding_id],
        ).fetchall()
        variants = conn.execute(
            "SELECT raw_value, context_hash, save_status, occurrences FROM work.raw_variant "
            "WHERE binding_id = %s ORDER BY 1, 2",
            [binding_id],
        ).fetchall()
        cells = conn.execute(
            "SELECT raw_cell, context_hash, split_status, part_value_ids, occurrences "
            "FROM work.raw_cell WHERE binding_id = %s ORDER BY 1, 2",
            [binding_id],
        ).fetchall()
    return values, variants, cells


def _check_ok_and_failed(work_db: WorkDb, binding_id: int, exp: Expect) -> None:
    """The good spellings are all there with their counts and no failed marker is missing."""
    variants = read_variants(work_db, binding_id)
    ok = {k: r["occurrences"] for k, r in variants.items() if r["save_status"] == "ok"}
    assert ok == exp.variants, "ok raw_variant rows differ from the fixture's own rows"
    failed = _failed_variants(work_db, binding_id)
    assert dict(Counter(h for _, h, _ in failed)) == exp.failed_variant_hashes, (
        "failed raw_variant rows per context_hash differ from the fixture's own rows"
    )
    for raw, _, _ in failed:
        for part in exp.failed_variant_parts:
            assert part in raw, f"failed raw_value {raw!r} does not identify {part!r}"


# --------------------------------------------------------------------------- the tests


def test_P1_S02_rt1_bad_json_cells_fail_only_themselves(
    request: pytest.FixtureRequest, work_db: WorkDb
) -> None:
    """RT-1: the run returns, every good cell loaded, each bad cell is a raw_cell row marked
    'failed' with no parts, and no bad value left anything half-written."""
    with _rt1(request, work_db) as (run, exp):
        values = read_values(work_db, run.binding_id)
        # An unstorable cell must not leave a placeholder decision unit either: the fixture's
        # good values are ALL the ok observed_value rows (no FK forces a placeholder for a cell).
        assert {k: v["occurrences"] for k, v in values.items()} == exp.values, (
            "observed_value rows differ from the fixture's own rows"
        )
        _check_ok_and_failed(work_db, run.binding_id, exp)
        cells = read_cells(work_db, run.binding_id)
        assert set(cells) == set(exp.cells) | set(exp.failed_cells), (
            "raw_cell keys differ from the fixture's own cells"
        )
        for (raw, h), (status, norms, n) in exp.cells.items():
            row = cells[(raw, h)]
            assert row["split_status"] == status, f"{raw!r}: split_status {row['split_status']!r}"
            assert row["occurrences"] == n, f"{raw!r}: occurrences {row['occurrences']}"
            assert row["part_value_ids"] == [values[(nm, h)]["value_id"] for nm in norms], (
                f"{raw!r}: part_value_ids wrong or in the wrong order"
            )
        for (raw, h), n in exp.failed_cells.items():
            row = cells[(raw, h)]
            assert row["split_status"] == "failed", f"{raw!r} is not marked failed"
            assert row["part_value_ids"] == [], f"{raw!r}: a failed cell has parts"
            assert row["occurrences"] == n, f"{raw!r}: occurrences {row['occurrences']}"


def test_P1_S02_rt2_clickhouse_nul_value_fails_only_its_own_row(
    request: pytest.FixtureRequest, work_db: WorkDb
) -> None:
    """RT-2: after a clean run, a String value with a real NUL byte fails alone: the run
    returns, Python and SQL keep their counts, and the offending spelling is marked failed."""
    with _rt2_nul_value(request, work_db) as (run, exp):
        values = read_values(work_db, run.binding_id)
        for (norm, h), n in exp.values.items():
            assert values[(norm, h)]["occurrences"] == n, (
                f"{norm!r}: the NUL value changed another value's count"
            )
        _check_ok_and_failed(work_db, run.binding_id, exp)


def test_P1_S02_rt2_clickhouse_nul_context_fails_only_its_own_pair(
    request: pytest.FixtureRequest, work_db: WorkDb
) -> None:
    """RT-2 second fixture: a NUL byte in a context column fails only its pair: Python/DE
    loads, and exactly one raw_variant row carries the (queryable) hash of the bad context."""
    with _rt2_nul_context(request, work_db) as (run, exp):
        values = read_values(work_db, run.binding_id)
        for (norm, h), n in exp.values.items():
            assert values[(norm, h)]["occurrences"] == n, (
                f"{norm!r}: the untranslatable context changed another value's count"
            )
        _check_ok_and_failed(work_db, run.binding_id, exp)


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_P1_S02_after_a_partial_failure_the_0018_guards_still_hold(
    request: pytest.FixtureRequest, work_db: WorkDb, name: str
) -> None:
    """Owner decision #284 round 2: a run with failed values leaves nothing half-written — every
    raw_variant still points at a value of its OWN binding and every part_value_ids entry of an
    ok cell still exists (the 0018 rules), and the markers themselves are queryable."""
    with SCENARIOS[name](request, work_db) as (run, exp):
        want = len(exp.failed_cells) + sum(exp.failed_variant_hashes.values())
        got = len(_failed_cells(work_db, run.binding_id)) + len(
            _failed_variants(work_db, run.binding_id)
        )
        assert got >= want, "the partial failure left nothing marked (a markerless 'success'?)"
        with psycopg.connect(work_db.admin_url()) as conn:
            row = conn.execute(VARIANTS_OUTSIDE_OWN_VALUES, [run.binding_id]).fetchone()
            assert row is not None
            assert row[0] == 0, f"{row[0]} raw_variant rows point outside the binding's own values"
            row = conn.execute(OK_CELL_PARTS_MISSING, [run.binding_id]).fetchone()
            assert row is not None
            assert row[0] == 0, f"{row[0]} part_value_ids of ok cells reference no observed_value"


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_P1_S02_second_clean_run_marks_nothing_new_failed(
    request: pytest.FixtureRequest, work_db: WorkDb, name: str
) -> None:
    """A second run over the unchanged table changes nothing: same ok rows with the same
    counts, the same failed markers — nothing new fails, nothing is rewritten."""
    with SCENARIOS[name](request, work_db) as (run, exp):
        before = _state(work_db, run.binding_id)
        assert (
            before[1]
            and any(r[2] == "failed" for r in before[1])
            or any(r[2] == "failed" for r in before[2])
        ), "the scenario reached no failed marker to begin with"
        run.stream()
        after = _state(work_db, run.binding_id)
        assert after == before, "a second run over the unchanged table changed the stored state"
