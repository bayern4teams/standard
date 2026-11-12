"""P1-S12 contract tests T01-T03 and their extras: `std writeback apply` for a ClickHouse binding
(20-phase-1.md P1-S12; design.md D14, #40, #117).

The plan: the app creates `std.map_<b>_new` with the same `CREATE TABLE` as `std.map_<b>`, inserts
the new mapping, swaps the two tables with `EXCHANGE TABLES`, drops the helper table, reloads
`std.dict_<b>` and checks `system.dictionaries` (`status = 'LOADED'`, `element_count` = the rows
inserted, `last_exception = ''`); on a mismatch it stops with the exception text and exchanges the
tables back. The source table gets 0 bytes of new data. The tests read only what the plan names:
the ALIAS columns, `system.parts`, `system.mutations`, `system.dictionaries`, `std.map_<b>` and
`work.write_batch` / `work.write_history_key` (20-phase-1.md P1-S09).
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s08_world import NO_DEPENDENCY_CHECK
from p1_s09_world import oracle
from p1_s12_world import (
    FILLER,
    SAME_TABLE_CONTEXT,
    STATUS_COL,
    assert_all_written,
    assert_dictionary_loaded,
    atomic_rows,
    ch_world,
    compare_atomic,
    create_atomic_table,
    dictionary_state,
    exception_names,
    map_content,
    parts,
    plant,
    read_atomic,
    remap,
)
from support.containers import ChServer, PgServer, WorkDb

ROWS, VALUES = 3000, 40


def no_ctx(row: tuple[object, ...]) -> dict[str, object]:
    """The binding has no context: every key is `{}`."""
    return {}


def country_ctx(row: tuple[object, ...]) -> dict[str, object]:
    return {"country": row[2]}


def test_P1_S12_T01_alias_values_equal_the_oracle_for_every_row(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """A same-table context (`country`, NULL for some rows) over about 200 values in every state."""
    data, groups = atomic_rows(rng, ROWS, VALUES, context=True)
    with ch_world(
        refdb, src_ch, work_db, tmp_path,
        build=lambda c, d: create_atomic_table(c, d, data), context=SAME_TABLE_CONTEXT,
    ) as w:  # fmt: skip
        plant(work_db, w.binding_id, groups)
        want = oracle(work_db, w.binding_id)
        w.apply_ok()

        rep = compare_atomic(read_atomic(w), want, country_ctx)
        assert_all_written(rep, want, ROWS)
        assert {status for _, status in want.values()} >= {
            "resolved", "needs_review", "ambiguous", "invalid",
        }, "the fixture must cover every status"  # fmt: skip
        assert sum(1 for i, _ in want.values() if i is None) > 0, "no value without an ID"
        # The map holds exactly the planted keys, and the dictionary loaded all of them (step 5).
        assert len(map_content(w, ("country",))) == len(want)
        assert_dictionary_loaded(w, len(want))


def test_P1_S12_T01_a_missing_dictionary_stops_apply_with_the_plan_hint(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Step 1: apply checks that the dictionary and the ALIAS columns exist, else prints the plan
    hint. The ALIAS columns are there (the DBA ran the script), the dictionary is dropped."""
    data, groups = atomic_rows(rng, 200, 10, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        w.admin.command(f"DROP DICTIONARY std.dict_{w.binding_id}", settings=NO_DEPENDENCY_CHECK)

        code, printed = w.apply()
        assert code != 0, (
            f"apply ran although std.dict_{w.binding_id} is missing:\n{printed[-1500:]}"
        )
        assert f"dict_{w.binding_id}" in printed, f"the missing dictionary is not named:\n{printed}"
        assert "std writeback plan" in printed, f"the plan hint is missing:\n{printed[-1500:]}"
        assert w.count(f"std.map_{w.binding_id}") == 0, "apply wrote a map"
        helper = f"map_{w.binding_id}_new"
        assert (
            w.scalar("SELECT count() FROM system.tables WHERE name = {n:String}", {"n": helper})
            == 0
        )


def test_P1_S12_T01_a_second_apply_swaps_in_the_new_map_and_leaves_no_helper_table(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Steps 3-5: the second map replaces the first (a value whose decision changed shows the new
    ID, nothing of the old map stays), and `std` holds only the map and the dictionary."""
    data, groups = atomic_rows(rng, ROWS, VALUES, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        want1 = oracle(work_db, w.binding_id)
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want1, no_ctx), want1, ROWS)

        assert remap(work_db, w.binding_id) > 0
        want2 = oracle(work_db, w.binding_id)
        assert want2 != want1, "the fixture's second decision changed nothing"
        w.apply_ok()

        assert_all_written(compare_atomic(read_atomic(w, ""), want2, no_ctx), want2, ROWS)
        assert len(map_content(w)) == len(want2)
        assert_dictionary_loaded(w, len(want2))
        names = {r[0] for r in w.rows("SELECT name FROM system.tables WHERE database = 'std'")}
        assert names == {f"map_{w.binding_id}", f"dict_{w.binding_id}"}, f"`std` holds {names}"


def test_P1_S12_T01_a_map_of_more_than_one_insert_is_complete(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Step 3 inserts 100,000 rows at a time: a map of 100,120 keys needs two inserts."""
    n = 100_120
    data = [[i, f"v{i:06d}", None, FILLER] for i in range(1, n + 1)]
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, {(str(row[1]), "{}"): 1 for row in data})
        want = oracle(work_db, w.binding_id)
        assert len(want) == n
        w.apply_ok()

        assert w.count(f"std.map_{w.binding_id}") == n
        assert_dictionary_loaded(w, n)
        assert_all_written(compare_atomic(read_atomic(w, ""), want, no_ctx), want, n)


def test_P1_S12_T01_history_keys_hold_the_old_map_content_and_the_new_one(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Step 2: a `write_history_key` row per key with the content read from `std.map_<b>` (none
    before the first apply) and the new content; the key of a value changed by a later decision
    shows the earlier content as `old_entity`."""
    data, groups = atomic_rows(rng, ROWS, VALUES, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        want1 = oracle(work_db, w.binding_id)
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want1, no_ctx), want1, ROWS)
        first = w.batches()
        assert [(b["kind"], b["status"]) for b in first] == [("id_status", "done")], first
        keys1 = {k["raw_value"]: k for k in w.history_keys(first[0]["batch_id"])}
        assert set(keys1) == {raw for raw, _ in want1}, "a history key per mapped raw value"
        for (raw, _), (entity, status) in want1.items():
            k = keys1[raw]
            assert k["context"] == {} and k["old_entity"] is None, k
            assert k["new_entity"]["status"] == status, (raw, k["new_entity"])
            assert (k["new_entity"].get("entity_id") or None) == entity, (raw, k["new_entity"])

        assert remap(work_db, w.binding_id) > 0
        want2 = oracle(work_db, w.binding_id)
        w.apply_ok()
        second = w.batches()
        assert [b["status"] for b in second] == ["done", "done"], second
        keys2 = {k["raw_value"]: k for k in w.history_keys(second[1]["batch_id"])}
        changed = [key for key in want2 if want2[key] != want1[key]]
        assert changed, "the fixture's second decision changed nothing"
        for key in changed:
            k = keys2[key[0]]
            assert k["old_entity"] is not None, k
            assert k["old_entity"]["status"] == want1[key][1], (key, k)
            assert (k["old_entity"].get("entity_id") or None) == want1[key][0], (key, k)
            assert k["new_entity"]["status"] == want2[key][1], (key, k)
            assert (k["new_entity"].get("entity_id") or None) == want2[key][0], (key, k)


def test_P1_S12_T02_apply_writes_no_byte_into_the_source_table(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    data, groups = atomic_rows(rng, ROWS, VALUES, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        before = parts(w)
        assert sum(rows for _, rows, _ in before) == ROWS and before

        w.apply_ok()

        shown = w.count("t", "WHERE", STATUS_COL, "IS NOT NULL")
        assert shown > 0, "apply made no ALIAS value visible: nothing was tested"
        after = parts(w)
        assert after == before, f"the source parts changed:\n before {before}\n after  {after}"
        mutations = w.scalar(
            "SELECT count() FROM system.mutations WHERE database = {d:String} AND table = 't'",
            {"d": w.db.database},
        )
        assert mutations == 0, f"{mutations} mutations on the source table"
        assert w.count("t") == ROWS
        assert w.count("t", "WHERE note !=", repr(FILLER)) == 0


def test_P1_S12_T03_a_dictionary_load_failure_keeps_the_previous_mapping(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`REVOKE SELECT` of the map from `std_dict`: the reload fails, apply stops with the
    exception, the tables are exchanged back, the dictionary still serves the previous mapping."""
    data, groups = atomic_rows(rng, 2000, 30, context=False)
    with ch_world(
        refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
    ) as w:
        plant(work_db, w.binding_id, groups)
        want1 = oracle(work_db, w.binding_id)
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want1, no_ctx), want1, 2000)
        map_before = map_content(w)
        assert [b["status"] for b in w.batches()] == ["done"]

        w.admin.command(w.sql("REVOKE SELECT ON", f"std.map_{w.binding_id}", "FROM std_dict"))
        assert remap(work_db, w.binding_id) > 0
        want2 = oracle(work_db, w.binding_id)
        assert want2 != want1, "the fixture's second decision changed nothing"

        code, printed = w.apply()
        assert code != 0, (
            f"apply succeeded although std_dict cannot read the map:\n{printed[-1500:]}"
        )
        _, _, exception = dictionary_state(w)
        assert exception, "system.dictionaries has no last_exception: the reload did not fail"
        names = exception_names(exception)
        assert names, f"no ClickHouse error name in the dictionary exception: {exception[:300]}"
        assert names[0] in printed, (
            f"apply did not print the dictionary exception ({names[0]}):\n{printed[-1500:]}"
        )

        # The previous mapping is still served, and the previous map table is back.
        assert_all_written(compare_atomic(read_atomic(w, ""), want1, no_ctx), want1, 2000)
        assert map_content(w) == map_before, "the previous map was not restored"
        assert [b["status"] for b in w.batches()] == ["done", "failed"]

        # After the DBA's repair the next apply works.
        w.admin.command(w.sql("GRANT SELECT ON", f"std.map_{w.binding_id}", "TO std_dict"))
        w.apply_ok()
        assert_all_written(compare_atomic(read_atomic(w, ""), want2, no_ctx), want2, 2000)
        assert [b["status"] for b in w.batches()] == ["done", "failed", "done"]
        assert_dictionary_loaded(w, len(want2))
