# P1-S04 tests fail before the implementation (L3)

Run on the server (clone `~/std-run/standard-b` at 1e5eef8, source tree without
`bindings/actions.py`), `pytest -q -p no:randomly --runxfail tests/contract/p1_s04`, log
`~/std-run/b-s04-2.log`: **15 failed in 36.87s**, 0 passed, 0 errors. The first run (9697aec, log
`~/std-run/b-s04-1.log`) gave the same 15 failures (`15 failed in 35.66s`).

Every test fails for the missing behaviour: the first P1-S04 command it drives exits 2 with
`std <group> <command>: not implemented in this version`. Everything before that command ran
(source tables, roles and grants, `std profile run`, `std bindings suggest`, the owner-only
`std bindings confirm` under a pseudo-terminal). No test failed on a fixture, an import or a typo.

| Test | Fails at | Failure |
|---|---|---|
| T01 `postgres_table_owner_detects_W` | `p1_s04_world.py:310` (`run_ok`) | AssertionError: `std writemode detect --db testpg` exited 2: `std writemode detect: not implemented in this version` |
| T01 `postgres_member_of_the_owner_role_detects_W` | same | same |
| T01 `postgres_select_and_column_update_detects_D` | same | same |
| T01 `postgres_owner_of_one_of_two_bound_tables_detects_D` | same | same |
| T01 `clickhouse_full_grants_detect_W` | same | AssertionError: `std writemode detect --db testch` exited 2: `std writemode detect: not implemented in this version` |
| T01 `clickhouse_read_only_user_detects_D` | same | same |
| T01 `clickhouse_alter_without_create_on_std_detects_D` | same | same |
| `writemode_confirm_is_owner_only_and_recorded_as_human` | `test_p1_s04_writemode.py:198` | AssertionError: exit 2 without a TTY, not 3: `std writemode confirm: not implemented in this version` |
| T02 `mode_R_postgres_apply_is_refused_and_only_selects_ran` | `test_p1_s04_mode_r.py:61` (`confirm_mode_r`) | AssertionError: `std writemode confirm --mode R` exited 2: `std writemode confirm: not implemented in this version` |
| T02 `mode_R_clickhouse_apply_is_refused_and_only_selects_ran` | same | same |
| T03 `no_row_key_means_no_in_place_and_confirm_in_place_fails` | `p1_s04_world.py:310` (`run_ok`) | AssertionError: `std actions suggest --binding 1` exited 2: `std actions suggest: not implemented in this version` |
| T03 `in_place_is_suggested_with_a_row_key_and_confirm_is_owner_only` | same | same |
| T03 `in_place_is_not_suggested_for_a_json_array_column` | same | same |
| T03 `in_place_is_not_suggested_on_clickhouse` | same | same |
| T04 `column_name_over_63_bytes_with_std_status_fails` | `test_p1_s04_actions.py:191` | AssertionError: the 63-byte message is not in the output (`std actions suggest: not implemented in this version`) |

## The code after the failing line (probe)

Each test stops at its first P1-S04 command, so the lines after it did not run. A probe that is
not a contract test and is not committed (`~/std-run/probe-s04/test_probe_s04.py`, log
`~/std-run/b-s04-probe1.log`, **3 passed in 15.27s**) ran those helpers on the same containers:

| Assumption | Result |
|---|---|
| `GRANT CREATE DICTIONARY / CREATE TABLE ON std.*` for a ClickHouse database that does not exist | accepted (the three ClickHouse T01 tests and the ClickHouse T02 test ran these grants before they failed); `system.grants` then holds `CREATE TABLE` and `CREATE DICTIONARY` with `database = 'std'` |
| `system.query_log` holds the queries of the test's user | yes after `SYSTEM FLUSH LOGS`: the marker and the three queries of the client's connect, all `query_kind = 'Select'`; an `ALTER TABLE ... ADD COLUMN` of the user appears as `QueryStart`/`Alter`, a refused `DROP TABLE` as `ExceptionBeforeStart`/`Drop` |
| the `pg_stat_activity` sampling thread sees the app user | the marker is seen, also when the block ends at once (after the fix below); a session that reads in a transaction shows `SELECT ...` and `COMMIT` (both allowed); a session that runs `ALTER TABLE ... ADD COLUMN` and stays 0.3 s is reported |
| the SQL that reads `work.source_db`, `work.column_action`, `work.decision_event` | runs; after profile and binding confirm: both modes NULL, no `column_action` row, no `writemode.confirm` or `action.confirm` event |
| `as_user` makes the test's user the app user (`.env` stays mode 600) | `std profile run` then connects as that user on PostgreSQL (`CLOSE "std_profile"` and one `SELECT`, both allowed) and on ClickHouse (5 queries, all `Select`) |

One test defect was fixed before run 2 (no assertion changed): the sampling loop of `pg_sessions`
checked the stop flag before its first sample, so a command that ended before the thread had
connected would have left no sample and the marker assertion would have failed for the wrong
reason. The loop now samples first.

## Guards

`uv run ruff check tests/contract/p1_s04` and `uv run ruff format --check tests/contract/p1_s04`:
clean. `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"`: see
progress.md (run on the commit that adds this file).

Not yet shown: that each test passes after the implementation.
