# P1-S10: tests fail first (L3)

Run: server clone B at `1c718b2`, `uv run pytest -q -p no:randomly --runxfail tests/contract/p1_s10`,
log `b-s10-test-1.log`: **`10 failed in 47.20s`**. The containers, the worlds (PostgreSQL id_status,
in-place, ClickHouse), `std writeback apply`, the manual changes and every premise assertion before
the undo work (no import, fixture or setup error): `std writeback undo` is still unbuilt (`cli.py`
answers "not implemented in this version", exit 2), so each test fails at its first call of the undo.
No test is marked xfail; `--runxfail` is used only because `P1-S10` is in `tests/pending.txt`.

Helper check: a probe (`tests/contract/p1_s10/probe_s10_t02.py`, server clone B only, not committed;
log `b-s10-probe-1.log`) replaces the undo of T02 by a hand-written SQL undo and runs the T02 body:
it passes (`XPASS(strict)` under the pending marker), so the expected values, the skipped count
(read from the payload of `writeback.undo`) and the bookkeeping helpers are not the cause of the
failures above.

| Test | Failure |
|---|---|
| `test_P1_S10_T01_postgres_apply_then_undo_gives_the_table_back_exactly` | `AssertionError: std writeback undo exited 2: std writeback undo: not implemented in this version` |
| `test_P1_S10_T01_in_place_apply_then_undo_gives_the_table_back_exactly` | same |
| `test_P1_S10_T01_clickhouse_the_alias_columns_show_the_state_before_apply_after_undo` | same |
| `test_P1_S10_T01_clickhouse_undo_of_a_later_batch_restores_the_previous_map` | same |
| `test_P1_S10_T02_rows_written_by_a_newer_batch_are_untouched_and_counted` | same |
| `test_P1_S10_T03_in_place_rows_changed_by_hand_keep_their_value_and_are_reported` | same |
| `test_P1_S10_T04_history_rows_cannot_be_deleted_and_stay_after_an_undo` | same (the trigger itself already holds since P1-S09; the test needs the undo first, choice 8) |
| `test_P1_S10_owner_only_the_undo_without_a_terminal_changes_nothing` (extra) | `AssertionError: exit 2: std writeback undo: not implemented in this version` (`assert 2 == 3`) |
| `test_P1_S10_a_batch_is_undone_once_and_an_unknown_batch_is_refused` (extra) | same as T01: the first undo exits 2 |
| `test_P1_S10_an_apply_after_an_undo_writes_the_mapping_again` (extra) | same as T01: the undo exits 2 |

## Red-team regression: RT-6 (2026-11-14)

`tests/regression/p1_s10/test_rt6_undo_after_older_undone.py`, server run `~/std-run/b-rt6-1.log`: `1 failed, 1 passed`.
Fails for the expected reason: after apply A, remap, apply B and undo A, the undo of B exits 0 (`batch 2 undone, 3007 rows put back,
rows skipped: 2944`) instead of being refused. The second test (apply B only after A was undone, then undo B) passes before and after: it guards
against refusing a normal order.

## Red-team regression: RT-10 and RT-9 (2026-11-14)

Server run `~/std-run/b-rt10-1.log`: `2 failed`, both for the expected reason.

- `tests/regression/p1_s10/test_rt10_same_entity_name_undo.py`: the written name `ALPHA ONE` is also a raw spelling of the same entity; undo over
  several chunks prints `batch 1 undone, 724 rows put back, rows skipped: 176`, the table holds 124 x `alpha one` and 476 x `ALPHA ONE`
  (loaded 300 and 300).
- `tests/regression/p1_s10/test_rt9_row_key_changes_after_apply.py`: `row_key` set to `{id,note}` after the apply; undo prints `batch 1 undone,
  20 rows put back, rows skipped: 20`, exit 0, the table hash differs from the one before the apply.
