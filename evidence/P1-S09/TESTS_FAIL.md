# P1-S09 tests fail first (L3)

Run `b-s09-test-3.log` on the test server (clone B, commit `f06f3d5`), `pytest -p no:randomly --runxfail
tests/contract/p1_s09`: `17 failed in 46.59s`; T08 re-run alone after a reorder of its assertions at `1fc6494`
(`b-s09-test-4.log`): `1 failed`. Earlier runs: `b-s09-test-1.log` (all but T07): `16 failed in 39.97s`;
`b-s09-test-2.log` (T07 alone): `1 failed in 9.76s`. Every test fails for the missing behaviour. In every
test that calls `apply` the whole pipeline up to it ran first: source tables of up to 1,000,000 rows,
profile, suggest, set-context (T01, T08), binding confirm, write mode confirm, action confirm
(owner-only commands under a pseudo-terminal), `std writeback plan`, the DBA's script, the planted
stdwork rows. Then:

- `std writeback apply` today does what P1-S08 left: it exits 0 and writes nothing (no mapping write).
- the plan's `--chunk-rows` option does not exist (`std: error: unrecognized arguments`, exit 2).
- migration tables `work.write_batch`, `work.write_history_key`, `work.write_history` do not exist.

Probes (the test bodies are right, not run against the implementation): `probe_s09_apply.py`
(`b-s09-probe-1.log`, 2 passed): the plan's UPDATE of step 6, by hand, on the same fixture (with and
without the three-key context and join) leaves a table that `compare` and `assert_all_written` accept.
`probe_s09_size.py` (`b-s09-probe-2.log`, 1 passed): the plan's block-range chunks of 10,000 rows with a
plain VACUUM between chunks, by hand, on the 100,000-row fixture of T02: size ratio 1.236 (bound 1.3),
same `relfilenode`, every row equals the oracle. Both probe files are left untracked in clone B
(`tests/contract/p1_s09/probe_s09_*.py`; not collected by pytest).

| Test | Failure reason |
|---|---|
| `test_P1_S09_T01_every_row_has_the_id_and_status_of_its_value_and_context` | `AssertionError: 198038 rows that have a mapping are still (NULL, NULL)` (200,000 rows; `apply` exited 0 and wrote nothing) |
| `test_P1_S09_T02_the_table_is_not_rewritten_and_does_not_grow_past_one_point_three` | `AssertionError: 98968 rows that have a mapping are still (NULL, NULL)` (100,000 rows) |
| `test_P1_S09_T03_a_crash_after_chunk_three_is_resumed_with_chunk_four` | `psycopg.errors.UndefinedTable: relation "work.write_batch" does not exist` (the first assertion, a non-zero exit of the crashing `apply`, holds today only because `--chunk-rows` exits 2; the batch assertions after it fail) |
| `test_P1_S09_T04_mode_d_with_autovacuum_off_stops_with_exit_four_and_waiting_vacuum` | `AssertionError: exit 2, not 4: std: error: unrecognized arguments: --chunk-rows 2000` |
| `test_P1_S09_T05_a_json_array_column_gets_id_and_status_arrays` | `AssertionError: 120 wrong rows, first: id 1 cell ...: got (None, None), want ([20008, None, None], ['resolved', 'needs_review', ...])` |
| `test_P1_S09_T06_a_second_apply_with_no_change_updates_no_row` | `AssertionError: 0 row updates for 19777 rows with a mapping` |
| `test_P1_S09_T07_one_million_rows_in_chunks_of_ten_thousand_match_the_oracle` | `AssertionError: apply exited 2: std: error: unrecognized arguments: --chunk-rows 10000` |
| `test_P1_S09_T08_inserts_during_apply_are_written_or_null_never_wrong` | `AssertionError: apply exited 2 with concurrent inserts: std: error: unrecognized arguments: --chunk-rows 2000` |
| `test_P1_S09_a_merged_entity_is_written_as_its_survivor` | `AssertionError: 4956 rows that have a mapping are still (NULL, NULL)` |
| `test_P1_S09_migration_creates_the_three_tables_with_their_columns` | `psycopg.errors.UndefinedTable: relation "work.write_batch" does not exist` (raised by the privilege query on `work.write_batch`; the column lists read from `information_schema` are empty) |
| `test_P1_S09_migration_write_batch_checks_kind_and_status[id_status-running-True]` | `psycopg.errors.UndefinedTable: relation "work.write_batch" does not exist` |
| `test_P1_S09_migration_write_batch_checks_kind_and_status[in_place-waiting_vacuum-True]` | same |
| `test_P1_S09_migration_write_batch_checks_kind_and_status[undo-undone-True]` | same |
| `test_P1_S09_migration_write_batch_checks_kind_and_status[clone-running-False]` | same (the test expects `CheckViolation`; it gets `UndefinedTable`) |
| `test_P1_S09_migration_write_batch_checks_kind_and_status[id_status-paused-False]` | same |
| `test_P1_S09_migration_write_history_is_append_only` | `psycopg.errors.UndefinedTable: relation "work.write_batch" does not exist` |
| `test_P1_S09_migration_write_history_key_allows_only_more_rows_updated` | same |
