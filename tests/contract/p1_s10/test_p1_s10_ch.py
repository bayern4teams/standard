"""P1-S10 contract test T01 on ClickHouse (20-phase-1.md P1-S10, undo; X1.2).

The undo of a ClickHouse batch rebuilds `std.map_<b>` from the `old_entity` of the batch's
`write_history_key` rows and reloads the dictionary: the ALIAS columns `<col>_std_id` and
`<col>_std_status` then show what they showed before the batch. The original batch becomes
`undone`; a `write_batch(kind = 'undo')` and the event `writeback.undo` are recorded.
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s09_world import oracle
from p1_s10_world import assert_undone, history_of, undo_ok
from p1_s12_world import (
    assert_all_written,
    assert_dictionary_loaded,
    atomic_rows,
    ch_world,
    compare_atomic,
    create_atomic_table,
    map_content,
    plant,
    read_atomic,
    remap,
)
from support.containers import ChServer, PgServer, WorkDb

ROWS, VALUES = 3000, 40


def no_ctx(row: tuple[object, ...]) -> dict[str, object]:
    """The binding has no context: every key is `{}`."""
    return {}


def test_P1_S10_T01_clickhouse_the_alias_columns_show_the_state_before_apply_after_undo(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    data, groups = atomic_rows(rng, ROWS, VALUES, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        want = oracle(work_db, w.binding_id)
        before = read_atomic(w, "")
        map_before = map_content(w)
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want, no_ctx), want, ROWS)
        assert read_atomic(w, "") != before, "apply changed nothing: the test proves nothing"
        [batch] = w.batches()
        history = history_of(work_db, batch["batch_id"])

        undo_ok(w.env, w.binding_id, batch["batch_id"])

        assert read_atomic(w, "") == before
        assert map_content(w) == map_before
        assert_dictionary_loaded(w, len(map_before))
        assert_undone(work_db, w.binding_id, batch["batch_id"], history, 1)


def test_P1_S10_T01_clickhouse_undo_of_a_later_batch_restores_the_previous_map(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Apply A, then B after a later decision, then undo B: the map and the ALIAS columns are as
    after A (the map is rebuilt from the `old_entity` values, which A wrote)."""
    data, groups = atomic_rows(rng, ROWS, VALUES, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        want_a = oracle(work_db, w.binding_id)
        w.apply_ok()
        after_a, map_a = read_atomic(w, ""), map_content(w)
        assert_all_written(compare_atomic(after_a, want_a, no_ctx), want_a, ROWS)
        assert remap(work_db, w.binding_id) > 0
        want_b = oracle(work_db, w.binding_id)
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want_b, no_ctx), want_b, ROWS)
        assert read_atomic(w, "") != after_a, "the second decision changed nothing"
        [batch_a, batch_b] = w.batches()
        history = history_of(work_db, batch_b["batch_id"])

        undo_ok(w.env, w.binding_id, batch_b["batch_id"])

        assert read_atomic(w, "") == after_a
        assert map_content(w) == map_a
        assert_dictionary_loaded(w, len(want_a))
        by_id = {b["batch_id"]: b for b in w.batches()}
        assert by_id[batch_a["batch_id"]]["status"] == "done", "batch A must stay done"
        assert_undone(work_db, w.binding_id, batch_b["batch_id"], history, 2)
