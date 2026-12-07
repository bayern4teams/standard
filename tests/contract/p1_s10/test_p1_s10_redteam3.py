"""P1-S10 red team round 3: a re-key landing BETWEEN two chunks of one batch, pinned (T90, T91;
RT-14 of evidence/P1-S10/REDTEAM.md).

A crash after chunk 1, a DBA re-keying `work.source_binding.row_key` and a resume leave the batch
history with TWO key shapes (the chunks before the re-key stored the old key columns, the chunks
after the new ones). The undo of such a batch must restore every row under the key shape its own
chunk recorded: exit 0, the table exactly as before the apply, honest counts, and a retry refused
with everything left in place — never a silent partial undo that exits 0 and marks the batch
`undone` with rows still holding the written name (the round-3 finding, probe_s10_r3_new
::test_n2_rekey_between_chunks_of_one_batch).
"""

from __future__ import annotations

import contextlib
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from p1_s09_world import CRASH, work_rows
from p1_s10_world import (
    assert_undone,
    batches,
    history_of,
    reported_skipped,
    table_hash,
    undo,
)
from p1_s11_world import (
    Unit,
    World,
    english,
    entities,
    exact,
    source_rows,
    spellings,
    world,
)
from support.containers import PgServer, WorkDb

PER_RAW = 200  # per_raw x 3 spellings x 2 units = 1200 rows, chunk_rows=100 => many chunks
NEW_KEY = ["id", "note"]  # the key the DBA sets between chunk 1 and the resume


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    """The DBA re-keys the binding (what a profile re-run stores in the binding)."""
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute(
            "UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s",
            [key, binding_id],
        )


def key_shapes(work: WorkDb, batch_id: int) -> list[tuple[str, ...]]:
    """The distinct key-name sets of the batch's history rows, sorted."""
    return sorted(
        tuple(r["ks"])
        for r in work_rows(
            work,
            "SELECT (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(row_key) k) AS ks "
            "FROM work.write_history WHERE batch_id = %s GROUP BY 1",
            [batch_id],
        )
    )


@contextlib.contextmanager
def mixed_shape_batch(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
) -> Iterator[tuple[World, dict[str, Any], dict[int, tuple[Any, ...]], str]]:
    """Crash the apply after chunk 1, re-key the binding, resume the same batch: its history
    holds both key shapes. Yields (world, crashed-then-done batch, loaded rows, table hash)."""
    with entities(refdb, "skill", [[english("canon a")], [english("canon b")]]) as ids:
        units: list[Unit] = [
            exact(spellings("red one"), ids[0]),
            exact(spellings("green one"), ids[1]),
        ]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=PER_RAW
        ) as w:
            loaded = source_rows(w.db)
            before = table_hash(w.db)
            crashed = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            assert crashed.returncode != 0, "the crash seam did not crash: the test proves nothing"
            [b] = w.batches()
            assert b["chunks_done"] == 1 and b["chunks_total"] > 1, (
                f"chunk 1 of {b['chunks_total']} done, the re-key must land between chunks"
            )
            set_key(w.work, w.binding_id, NEW_KEY)
            w.apply_ok(chunk_rows=100)  # the same batch resumes with the new key shape
            [b] = w.batches()
            assert key_shapes(work_db, b["batch_id"]) == [("id",), ("id", "note")], (
                "the batch history must hold the two key shapes for the test to mean anything"
            )
            yield w, b, loaded, before


def test_P1_S10_T90_undo_of_a_rekeyed_mid_batch_restores_every_row_under_its_own_shape(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-14: after crash, re-key, resume the undo exits 0, puts back EVERY row (the chunk-1 rows
    under the old key shape, the rest under the new one) and counts honestly; no row is left
    holding a written name and the batch bookkeeping is the normal one of a full undo."""
    with mixed_shape_batch(refdb, src_pg, work_db, tmp_path, rng) as (w, batch, loaded, before):
        history = history_of(work_db, batch["batch_id"])
        n_rows = PER_RAW * 6
        assert len(history[0]) == n_rows, f"{len(history[0])} history rows, {n_rows} rows of t"

        code, printed = undo(w.env, w.binding_id, batch["batch_id"])

        assert code == 0, f"`std writeback undo` exited {code}:\n{printed[-2000:]}"
        got = source_rows(w.db)
        unrestored = [r for r in loaded if got[r] != loaded[r]]
        assert not unrestored, (
            f"{len(unrestored)} of {len(loaded)} rows were not put back (RT-14 leaves the "
            f"chunk-1 rows holding the written name), first ids: {unrestored[:5]}"
        )
        assert table_hash(w.db) == before, "the table differs from its pre-apply snapshot"
        # the counts are honest: everything put back, nothing skipped (no silent partial undo)
        assert reported_skipped(work_db, printed) == 0, f"skipped was reported: {printed[-400:]}"
        [event] = work_rows(
            work_db,
            "SELECT payload FROM work.decision_event WHERE action = 'writeback.undo'",
            [],
        )
        assert event["payload"]["rows_restored"] == n_rows, event["payload"]
        assert event["payload"]["rows_skipped"] == 0, event["payload"]
        assert_undone(work_db, w.binding_id, batch["batch_id"], history, 1)


def test_P1_S10_T91_retry_after_the_full_undo_of_a_mixed_shape_batch_is_refused_inert(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-14's second half: once the mixed-shape batch is fully undone, a retry of the undo is
    refused (the batch is `undone`) and changes nothing — the table keeps the full restore and
    no second undo batch is recorded."""
    with mixed_shape_batch(refdb, src_pg, work_db, tmp_path, rng) as (w, batch, loaded, before):
        code, printed = undo(w.env, w.binding_id, batch["batch_id"])
        assert code == 0, f"the first undo exited {code}:\n{printed[-2000:]}"
        assert table_hash(w.db) == before, "the first undo did not restore the table"
        n_batches = len(batches(work_db, w.binding_id))

        retry_code, retry_printed = undo(w.env, w.binding_id, batch["batch_id"])

        assert retry_code != 0, f"the retry of a done undo exited 0:\n{retry_printed[-2000:]}"
        assert table_hash(w.db) == before, "the refused retry changed the table"
        assert source_rows(w.db) == loaded, "the refused retry changed the rows"
        after = batches(work_db, w.binding_id)
        assert len(after) == n_batches, f"the refused retry recorded a batch: {after}"
        assert [b["status"] for b in after if b["batch_id"] == batch["batch_id"]] == ["undone"]
