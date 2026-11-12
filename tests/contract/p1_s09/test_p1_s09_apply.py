"""P1-S09 contract tests T01, T02, T03, T06 and the survivor rule of step 2 (20-phase-1.md P1-S09).

`std writeback apply --binding ID` writes the ID and the status text of the mapping into
`<col>_std_id` and `<col>_std_status` of the source table, in chunks by block range, in place:
the table is not rewritten, a second apply changes nothing, and a crash is resumed. The test
reads stdwork and the source with its own SQL and checks every row against its own calculation
(`oracle`, `compare` in `p1_s09_world`).
"""

from __future__ import annotations

import contextlib
import random
from collections.abc import Iterator
from pathlib import Path

import psycopg
from p1_s04_world import out, pg_run
from p1_s09_world import (
    CRASH,
    assert_all_written,
    assert_unchanged_columns,
    compare,
    expected_rows,
    n_tup_upd,
    oracle,
    relfilenode,
    scalar,
    table_size,
    world,
)
from support.containers import PgServer, WorkDb

SIZE_FACTOR = 1.3  # X1.3 (20-phase-1.md P1-S09 T02)


def test_P1_S09_T01_every_row_has_the_id_and_status_of_its_value_and_context(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 200_000
    with world(
        refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=100, companies=25, context=True
    ) as w:
        want = oracle(w.work, w.binding_id)
        results_of: dict[str, set[tuple[int | None, str]]] = {}
        for (raw, _), result in want.items():
            results_of.setdefault(raw, set()).add(result)
        assert any(len(r) > 1 for r in results_of.values()), (
            "the fixture has no value whose result depends on its context"
        )

        w.apply_ok()

        assert_all_written(compare(w, want, table_rows=rows), want, rows)
        assert_unchanged_columns(w, rows)
        batches = w.batches()
        assert [(b["kind"], b["status"]) for b in batches] == [("id_status", "done")], batches
        assert batches[0]["chunks_done"] == batches[0]["chunks_total"] >= 2, batches


def test_P1_S09_T02_the_table_is_not_rewritten_and_does_not_grow_past_one_point_three(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 100_000
    with world(refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=300) as w:
        node_before, size_before = relfilenode(w.db), table_size(w.db)
        want = oracle(w.work, w.binding_id)

        w.apply_ok()
        pg_run(w.db, ["VACUUM public.t"])

        assert_all_written(compare(w, want, table_rows=rows), want, rows)  # it did write
        assert relfilenode(w.db) == node_before, "the table was rewritten (relfilenode changed)"
        size_after = table_size(w.db)
        assert size_after <= SIZE_FACTOR * size_before, (
            f"size {size_before} before, {size_after} after apply and vacuum "
            f"({size_after / size_before:.2f}x; a clone would be 2x or more)"
        )


def test_P1_S09_T03_a_crash_after_chunk_three_is_resumed_with_chunk_four(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 30_000
    with world(refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=200) as w:
        want = oracle(w.work, w.binding_id)
        total = expected_rows(w, want)

        crashed = w.apply(chunk_rows=3_000, extra_env={CRASH: "3"})
        assert crashed.returncode != 0, f"apply survived {CRASH}=3:\n{out(crashed)}"
        [batch] = w.batches()
        assert batch["status"] == "running", batch
        assert batch["chunks_done"] == 3, batch
        assert batch["chunks_total"] is not None and batch["chunks_total"] >= 5, batch
        written = scalar(w.db, "SELECT count(*) FROM public.t WHERE skills_std_status IS NOT NULL")
        assert 0 < written < total, f"{written} of {total} rows written after three chunks"

        w.apply_ok(chunk_rows=3_000)

        [batch] = w.batches()  # the same batch: apply resumes, it does not start again
        assert batch["status"] == "done", batch
        assert batch["chunks_done"] == batch["chunks_total"], batch
        assert batch["finished_at"] is not None, batch
        assert_all_written(compare(w, want, table_rows=rows), want, rows)


def test_P1_S09_T06_a_second_apply_with_no_change_updates_no_row(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 20_000
    with world(refdb, src_pg, work_db, tmp_path, rng, rows=rows, values=150) as w:
        want = oracle(w.work, w.binding_id)
        total = expected_rows(w, want)
        base = n_tup_upd(w.db)

        w.apply_ok()

        first = n_tup_upd(w.db) - base
        assert first == total, f"{first} row updates for {total} rows with a mapping"
        [batch] = w.batches()
        assert sum(k["rows_updated"] for k in w.history_keys(batch["batch_id"])) == total
        assert_all_written(compare(w, want, table_rows=rows), want, rows)

        w.apply_ok()

        assert n_tup_upd(w.db) - base == first, "the second apply updated rows"
        later = [b for b in w.batches() if b["batch_id"] != batch["batch_id"]]
        assert all(b["status"] == "done" for b in later), later
        assert sum(k["rows_updated"] for b in later for k in w.history_keys(b["batch_id"])) == 0
        assert_all_written(compare(w, want, table_rows=rows), want, rows)


@contextlib.contextmanager
def merged_chain(refdb: PgServer) -> Iterator[tuple[int, int, int]]:
    """Three `skill` entities in stdref, committed (the CLI is another process): `a` was merged
    into `b`, `b` into `c`. Removed again at the end."""
    ids: list[int] = []
    with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
        for status in ("merged", "merged", "active"):
            row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
            assert row is not None
            ids.append(int(row[0]))
            conn.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, "
                "created_event_id) VALUES (%s, 'skill', %s, 1, 0)",
                [ids[-1], status],
            )
        for old, new in ((ids[0], ids[1]), (ids[1], ids[2])):
            conn.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                "VALUES (%s, %s, 0)",
                [old, new],
            )
    try:
        yield ids[0], ids[1], ids[2]
    finally:
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
            conn.execute("DELETE FROM ref.entity_redirect WHERE old_entity_id = ANY(%s)", [ids])
            conn.execute("DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [ids])


def test_P1_S09_a_merged_entity_is_written_as_its_survivor(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    rows = 5_000
    with merged_chain(refdb) as (a, b, c):
        by_slot = (a, b, c)  # value_id % 3 picks the entity of a resolved value
        with world(
            refdb, src_pg, work_db, tmp_path, rng,
            rows=rows, values=60, entity_of=lambda vid: by_slot[vid % 3],
        ) as w:  # fmt: skip
            want = oracle(w.work, w.binding_id, survivor={a: c, b: c})
            ids = {i for i, _ in want.values() if i is not None}
            assert ids == {c}, f"the oracle has IDs {ids}, not only the survivor {c}"

            w.apply_ok()

            assert_all_written(compare(w, want, table_rows=rows), want, rows)
            merged = scalar(
                w.db,
                "SELECT count(*) FROM public.t WHERE skills_std_id = ANY(%s)",
                [[a, b]],
            )
            assert merged == 0, f"{merged} rows carry the ID of a merged entity"
