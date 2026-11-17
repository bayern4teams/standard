# P3-S07 tests: failure before the implementation

Run on the server clone at the WIP commit a9cc6cc (`srv-test.sh p3s07d --runxfail -q -p no:randomly tests/contract/p3_s07`, the step is
in `tests/pending.txt`): `7 failed in 67.81 s`. In every test the generated world builds without error first: the fresh stdref is
migrated, the `skill` entities are planted, the source (a PostgreSQL or ClickHouse test container) holds the rows, the binding is
confirmed with its write mode and column action, the DBA's script runs, `std run --binding` maps the values by tier 0, and the first
`std writeback apply` writes the source (the preconditions of each test, such as the rows written with A's ID, hold). The T03 stop and
restart of a test-owned PostgreSQL container was proved on its own (a scratch test, removed) with `1 passed`. No test needs the embedder,
the reranker or the decision model, and no test needs a real source database, so nothing is skipped and nothing is blocked-owner.
Each test then stops at its first use of the missing behaviour: the commands do not propagate, `work.writeback_pending` does not exist,
`std entity at` is a stub.

| Test | Failure reason |
|---|---|
| `test_P3_S07_T01_pg_a_review_approval_updates_the_postgresql_rows_with_no_extra_command` | `AssertionError: the rows right after std review pull: {1: (None, 'needs_review'), ...}, expected {1: (5000001, 'resolved'), ...}` (the review pull maps the values but the source rows are not written) |
| `test_P3_S07_T01_ch_a_review_approval_makes_the_clickhouse_alias_show_the_new_id` | same, read through the ClickHouse ALIAS columns |
| `test_P3_S07_T02_pg_a_merge_rewrites_the_postgresql_rows_of_the_merged_entity` | `AssertionError: the rows right after the merge: {1: (5000001, 'resolved'), ...}, expected {1: (5000002, 'resolved'), ...}` (the rows still carry A's ID) |
| `test_P3_S07_T02_ch_a_merge_makes_the_clickhouse_alias_show_the_survivor` | same, read through the ClickHouse ALIAS columns |
| `test_P3_S07_T03_a_stopped_source_keeps_the_mapping_change_and_pending_writes_it_later` | `psycopg.errors.UndefinedTable: relation "work.writeback_pending" does not exist` (after the stopped-source merge: the redirect and the mapping change already hold) |
| `test_P3_S07_T04_point_in_time_follows_the_mapping_and_the_redirects` | `AssertionError: std entity at --date ... exited 2: std entity at: not implemented in this version` (after the tier-0 run, the review rows and the real merge) |
| `test_P3_S07_T05_mode_r_propagation_writes_nothing_and_reports_stdwork_only` | `AssertionError: the merge does not report that the results are in stdwork only` (the merge printed `merged into ... 1 mappings moved` only) |

Not shown by this run, because each test stops at its first missing behaviour: the one-per-binding `writeback.apply` event and the link of
its payload to the trigger event (T01, T02), the count of updated rows (T01, T02 on PostgreSQL), the restart and `--pending` part and the
pending row's content (T03), every answer of `std entity at` and the instant t1 (T04), the source counters, the columns, the rows and the
write batches in mode R (T05; they are checked after the "stdwork only" assertion). Owner items (no test, the plan is silent):
evidence/P3-S07/progress.md.

## Red team round 1 (tests/contract/p3_s07/test_p3_s07_redteam1.py)

Run on the server at aaf2452: `6 failed in 33.12s`. Failures are injected with a source table lock, a trigger the test creates in its own source database, and SIGKILL of the command; no product seam.

| Test | Failure reason |
|---|---|
| `test_P3_S07_RT1_F1_a_successful_propagate_does_not_delete_the_pending_row_of_a_concurrent_one` | `AssertionError: the source shows {... 4: (5000003, 'resolved'), 5: (5000003, ...)}, the mapping says {... 4: (5000004, ...)}, and work.writeback_pending is empty` (M1 deleted the row that M2's failed write-back had left) |
| `test_P3_S07_RT1_F2_a_resumed_batch_does_not_write_the_old_mapping_and_report_success` | `AssertionError: rows after the second merge: {1: (5000002, ...), 2: (5000002, ...), 3: (5000002, ...)}, expected 5000003` (output: `batch 2 done, 1 chunks, 2 rows updated`: the first merge's open batch was resumed and reported) |
| `test_P3_S07_RT1_F2_pending_after_two_failed_changes_writes_the_current_mapping` | `AssertionError: rows after --pending: {1: (5000002, ...), ...}, expected 5000003` (the open batch of the first change is written) |
| `test_P3_S07_RT1_F3_a_command_killed_during_propagate_leaves_a_pending_row` | `AssertionError: work.writeback_pending after a command killed during write-back: []` (the setup asserts before it hold: mapping committed, source unwritten) |
| `test_P3_S07_RT1_F4_entity_at_with_a_date_only_answers` | `TypeError: can't compare offset-naive and offset-aware datetimes` (`pit.py::at`, exit 1, traceback) |
| `test_P3_S07_RT1_F4_entity_at_with_a_timestamp_without_an_offset_answers` | same `TypeError` |

F4 asserts no time zone rule (the plan names none): exit 0, no traceback, and the answer for a date two days ahead equals the answer for an explicit offset (same calendar day in every zone, after every mapping). Owner item: which zone a date or timestamp without an offset means.
