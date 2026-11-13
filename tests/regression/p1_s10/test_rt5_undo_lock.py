"""RT-5 regression (evidence/P1-S09/REDTEAM.md): `undo` takes the per-binding advisory lock that
`apply` holds, for PostgreSQL and for ClickHouse (the ClickHouse undo took none and could rebuild
the map while an apply of the binding ran)."""

from __future__ import annotations

import random
from pathlib import Path

import psycopg
from p1_s09_world import oracle
from p1_s09_world import world as pg_world
from p1_s10_world import batches, table_hash, undo
from p1_s12_world import atomic_rows, ch_world, create_atomic_table, map_content, plant, read_atomic
from support.containers import ChServer, PgServer, WorkDb

LOCK_CLASS = 0x57424B  # src/standard/writeback/pg.py::LOCK_CLASS


def hold_lock(work_db: WorkDb, binding_id: int) -> psycopg.Connection:  # type: ignore[type-arg]
    """What a running `apply` holds: the session lock of the binding."""
    conn = psycopg.connect(work_db.admin_url(), autocommit=True)
    [(got,)] = conn.execute(
        "SELECT pg_try_advisory_lock(%s, %s::int)", [LOCK_CLASS, binding_id]
    ).fetchall()
    assert got, "the lock was not free"
    return conn


def test_RT5_postgres_undo_waits_for_a_running_apply(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_world(refdb, src_pg, work_db, tmp_path, rng, rows=1500, values=30) as w:
        w.apply_ok(chunk_rows=500)
        after = table_hash(w.db)
        with hold_lock(work_db, w.binding_id):
            code, printed = undo(w.env, w.binding_id, w.batches()[0]["batch_id"])
        assert code != 0, printed[-2000:]
        assert "another" in printed and "Fix:" in printed, printed[-2000:]
        assert table_hash(w.db) == after
        assert [b["status"] for b in batches(work_db, w.binding_id)] == ["done"]


def test_RT5_clickhouse_undo_waits_for_a_running_apply(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    data, groups = atomic_rows(rng, 1500, 30, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        oracle(work_db, w.binding_id)
        w.apply_ok()
        after, map_after = read_atomic(w, ""), map_content(w)
        with hold_lock(work_db, w.binding_id):
            code, printed = undo(w.env, w.binding_id, w.batches()[0]["batch_id"])
        assert code != 0, printed[-2000:]
        assert "another" in printed and "Fix:" in printed, printed[-2000:]
        assert read_atomic(w, "") == after and map_content(w) == map_after
        assert [b["status"] for b in batches(work_db, w.binding_id)] == ["done"]
