"""P1-S10 contract tests T01, T02, T03 and T04 on PostgreSQL (20-phase-1.md P1-S10, undo; X1.2).

`std writeback undo --binding ID --batch BATCH_ID` of an `id_status` batch sets the two columns
back to the `old_entity` of every history key (NULL if none), only where the row still holds the
`new_entity`; rows a newer batch changed are skipped and counted. Of an `in_place` batch it sets
the bound column back to `old_value` only where it still holds `new_value`; rows changed by
someone else are skipped and reported. The original batch becomes `undone`, a
`write_batch(kind = 'undo')` and the event `writeback.undo` are recorded, and no history row is
ever deleted.
"""

from __future__ import annotations

import random
from pathlib import Path

import p1_s09_world as s09
import p1_s11_world as s11
import psycopg
import pytest
from p1_s04_world import noise
from p1_s10_world import (
    assert_undone,
    batches,
    history_of,
    reported_skipped,
    table_hash,
    undo_ok,
)
from p1_s12_world import remap
from support.containers import PgServer, WorkDb

ROWS = 6000


# --------------------------------------------------------------------------- T01


def test_P1_S10_T01_postgres_apply_then_undo_gives_the_table_back_exactly(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """X1.2 with a context (three keys and a join): the SHA-256 of all rows and all columns before
    apply equals the one after undo; between them the table differs."""
    with s09.world(
        refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=60, companies=10, context=True
    ) as w:
        before = table_hash(w.db)
        w.apply_ok(chunk_rows=500)
        want = s09.oracle(work_db, w.binding_id)
        s09.assert_all_written(s09.compare(w, want), want, ROWS)
        assert table_hash(w.db) != before, "apply changed nothing: the test proves nothing"
        [batch] = w.batches()
        history = history_of(work_db, batch["batch_id"])
        assert history[1], "apply wrote no history key"

        undo_ok(w.env, w.binding_id, batch["batch_id"])

        assert table_hash(w.db) == before
        assert_undone(work_db, w.binding_id, batch["batch_id"], history, 1)
        assert s09.scalar(
            w.db, "SELECT count(*) FROM public.t WHERE skills_std_id IS NOT NULL "
            "OR skills_std_status IS NOT NULL",
        ) == 0  # fmt: skip


def test_P1_S10_T01_in_place_apply_then_undo_gives_the_table_back_exactly(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """X1.2 for an in-place batch: the replaced values, IDs and statuses are all as loaded."""
    n_exact, n_other, per_raw = 12, 8, 5
    names = [f"std {x}" for x in noise(rng, n_exact)]
    bases = noise(rng, n_exact + n_other)
    with s11.entities(refdb, "skill", [[s11.english(n)] for n in names]) as ids:
        units = [s11.exact(s11.spellings(b), e) for b, e in zip(bases, ids, strict=False)]
        units += [
            s11.Unit(s11.spellings(b), "resolved", "related", 990_000 + i)
            for i, b in enumerate(bases[n_exact:])
        ]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw,
            extra=["not in the run 0001"], nulls=4,
        ) as w:  # fmt: skip
            before = table_hash(w.db)
            w.apply_ok(chunk_rows=200)
            changed = s11.source_rows(w.db)
            assert sum(changed[r][0] != w.originals[r] for r in changed) == n_exact * 3 * per_raw
            [batch] = w.batches()
            assert batch["kind"] == "in_place", batch
            history = history_of(work_db, batch["batch_id"])
            assert history[0], "the in-place batch wrote no history row"

            undo_ok(w.env, w.binding_id, batch["batch_id"])

            assert table_hash(w.db) == before
            assert {k: v[0] for k, v in s11.source_rows(w.db).items()} == w.originals
            assert_undone(work_db, w.binding_id, batch["batch_id"], history, 1)


# --------------------------------------------------------------------------- T02


def test_P1_S10_T02_rows_written_by_a_newer_batch_are_untouched_and_counted(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Apply A, then B after a later decision changed the result of every even value, then undo A:
    a row whose key B changed keeps B's result and is counted as skipped; every other row (B left
    it as A wrote it) goes back to what it was before A, (NULL, NULL)."""
    with s09.world(refdb, src_pg, work_db, tmp_path, rng, rows=ROWS, values=60) as w:
        with s09.connect(w.db, autocommit=True) as conn:
            raws = dict(conn.execute("SELECT id, skills FROM public.t").fetchall())
        want_a = s09.oracle(work_db, w.binding_id)
        w.apply_ok(chunk_rows=500)
        assert remap(work_db, w.binding_id) > 0
        want_b = s09.oracle(work_db, w.binding_id)
        w.apply_ok(chunk_rows=500)
        s09.assert_all_written(s09.compare(w, want_b), want_b, ROWS)
        [batch_a, batch_b] = w.batches()
        assert (batch_a["status"], batch_b["status"]) == ("done", "done")
        history = history_of(work_db, batch_a["batch_id"])
        none = (None, None)
        expected: dict[int, tuple[int | None, str | None]] = {}
        skipped = 0
        for rid, raw in raws.items():
            a, b = want_a.get((raw, "{}"), none), want_b.get((raw, "{}"), none)
            expected[rid] = none if raw is None or a == b else b
            skipped += raw is not None and a != b
        assert skipped > 0 and any(v == none for r, v in expected.items() if raws[r] is not None)

        printed = undo_ok(w.env, w.binding_id, batch_a["batch_id"])

        got = {rid: (row[1], row[2]) for rid, row in s11.source_rows(w.db).items()}
        wrong = [
            f"id {r}: got {got[r]}, want {expected[r]}" for r in expected if got[r] != expected[r]
        ]
        assert not wrong, f"{len(wrong)} rows are wrong, first: {wrong[:5]}"
        assert reported_skipped(work_db, printed) == skipped
        s09.assert_unchanged_columns(w, ROWS)
        by_id = {b["batch_id"]: b for b in batches(work_db, w.binding_id)}
        assert by_id[batch_b["batch_id"]]["status"] == "done", "the newer batch must stay done"
        assert_undone(work_db, w.binding_id, batch_a["batch_id"], history, 2)


# --------------------------------------------------------------------------- T03


def test_P1_S10_T03_in_place_rows_changed_by_hand_keep_their_value_and_are_reported(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Apply in-place, change 5 replaced rows by hand, undo: those 5 keep the manual value and are
    reported; every other row is exactly as loaded (value, ID, status, note)."""
    n_exact, n_other, per_raw = 15, 6, 6
    names = [f"std {x}" for x in noise(rng, n_exact)]
    bases = noise(rng, n_exact + n_other)
    with s11.entities(refdb, "skill", [[s11.english(n)] for n in names]) as ids:
        units = [s11.exact(s11.spellings(b), e) for b, e in zip(bases, ids, strict=False)]
        units += [
            s11.Unit(s11.spellings(b), "resolved", "value_narrower", 990_000 + i)
            for i, b in enumerate(bases[n_exact:])
        ]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw,
            extra=["not in the run 0001"], nulls=4,
        ) as w:  # fmt: skip
            loaded = s11.source_rows(w.db)
            w.apply_ok(chunk_rows=200)
            applied = s11.source_rows(w.db)
            replaced = sorted(r for r in applied if applied[r][0] != loaded[r][0])
            assert len(replaced) == n_exact * 3 * per_raw
            manual = sorted(rng.sample(replaced, 5))
            with s09.connect(w.db, autocommit=True) as conn:
                for rid in manual:
                    conn.execute(
                        "UPDATE public.t SET skills = %s WHERE id = %s", [f"manual {rid}", rid]
                    )
            [batch] = w.batches()
            history = history_of(work_db, batch["batch_id"])

            printed = undo_ok(w.env, w.binding_id, batch["batch_id"])

            got = s11.source_rows(w.db)
            assert {r: got[r][0] for r in manual} == {r: f"manual {r}" for r in manual}
            others = [r for r in loaded if r not in set(manual)]
            wrong = [
                f"id {r}: got {got[r]}, loaded {loaded[r]}" for r in others if got[r] != loaded[r]
            ]
            assert not wrong, f"{len(wrong)} of {len(others)} rows are not as loaded: {wrong[:5]}"
            assert reported_skipped(work_db, printed) == 5
            assert_undone(work_db, w.binding_id, batch["batch_id"], history, 1)


# --------------------------------------------------------------------------- T04


def test_P1_S10_T04_history_rows_cannot_be_deleted_and_stay_after_an_undo(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """After an in-place apply and its undo, `DELETE FROM work.write_history` fails for the admin
    and for the app user, and so do an UPDATE of it and a DELETE of the history keys; no row is
    gone: the undo kept every history row (the plan: "History rows are never deleted")."""
    n_exact, per_raw = 8, 4
    names = [f"std {x}" for x in noise(rng, n_exact)]
    bases = noise(rng, n_exact)
    with s11.entities(refdb, "skill", [[s11.english(n)] for n in names]) as ids:
        units = [s11.exact(s11.spellings(b), e) for b, e in zip(bases, ids, strict=True)]
        with s11.world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw
        ) as w:
            w.apply_ok()
            [batch] = w.batches()
            history = history_of(work_db, batch["batch_id"])
            assert len(history[0]) == n_exact * 3 * per_raw and history[1]

            undo_ok(w.env, w.binding_id, batch["batch_id"])

            assert history_of(work_db, batch["batch_id"]) == history
            statements = [
                "DELETE FROM work.write_history",
                "UPDATE work.write_history SET new_value = 'x'",
                "DELETE FROM work.write_history_key",
            ]
            for url in (work_db.admin_url(), work_db.app_url()):
                for statement in statements:
                    with (
                        psycopg.connect(url, autocommit=True) as conn,
                        pytest.raises(psycopg.Error),
                    ):
                        conn.execute(statement)  # type: ignore[arg-type]
            assert history_of(work_db, batch["batch_id"]) == history
