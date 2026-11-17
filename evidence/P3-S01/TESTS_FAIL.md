# P3-S01 tests: failure before the implementation

Run on the server clone at the WIP commit of this step (T03 strengthened to plant early failures and a later changed source) (`srv-test.sh ... --runxfail tests/contract/p3_s01`, the step is in
`tests/pending.txt`): `6 failed`. The tests need only the empty `refdb` and `work_db`; the fixtures and the ESCO
registration build without error. The migration `work.release_check` does not exist and `std release daily` is a
planned command, so every test stops at its first use of the missing behaviour. No test is blocked-owner (no model
is needed); nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S01_T01_due_sources_are_those_whose_cadence_has_passed` | `psycopg.errors.UndefinedTable: relation "work.release_check" does not exist` (seeding the history) |
| `test_P3_S01_T02_manual_source_with_new_version_raises_event_and_stdout_line` | same (seeding the check history before the run) |
| `test_P3_S01_T03_one_failing_source_does_not_stop_the_others` | same |
| `test_P3_S01_X01_release_check_table_and_phase3_action_types` | `AssertionError: work.release_check has columns [], plan: ['changed', 'checked_at', 'event_id', 'remote_version', 'source']` |
| `test_P3_S01_X02_a_source_never_checked_is_due` | `UndefinedTable: relation "work.release_check" does not exist` |
| `test_P3_S01_X03_unchanged_source_records_a_row_and_nothing_else` | same as T02 |

Not shown by this run: the behaviour of `std release daily` itself (`--dry-run`, the stdout line, the exit code), because
the missing table stops each test first. Today the command prints "not implemented" and exits 2.
