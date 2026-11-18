# P3-S09 tests: failure before the implementation

Run on the server clone at commit 52dcaa8 (`srv-test.sh p3s09a --runxfail -q -p no:randomly tests/contract/p3_s09`, the step is
in `tests/pending.txt`): `6 failed in 5.97s`. In every test that uses the world, the world builds without error first: the
`docker/refdb/` copy is started as a compose stack under a `std-test-refdb-<hex>` project, `std db migrate` runs, a fresh stdref
(a CIP release of a few rows, seeded) and the test's own stdwork are migrated, and the test's own `std ops orphan-check` (T02)
exits 0 on it. No test needs the embedder, the reranker or the decision model, and none needs a real source database or
off-site storage, so nothing is skipped and nothing is blocked-owner. Only small test databases are dumped; the 40 GB reference
database is never touched. After the run no container or volume of this project's stack remained (the other `std-test-*`
objects on the server are older runs and the Argilla stack, not from this step).

Each test then stops at its first use of the missing behaviour. `std ops backup` is the unbuilt stub (exit 2, "not implemented in
this version"); the helper `ops_command` fails on that text, so that no exit-code assertion passes by the stub's own exit code
(T01 expects 6; T02a and T04 expect non-zero). `standard.ops.backup` does not exist (T03).

| Test | Failure (exception and message) |
|---|---|
| `test_P3_S09_T01_a_backup_waits_and_exits_6_while_a_run_holds_the_lock_then_succeeds` | `AssertionError: `std ops backup` is not built yet: std ops backup: not implemented in this version` (`p3_s09_world.py::ops_command`), with the lock-holder subprocess running |
| `test_P3_S09_T02_restore_test_matches_the_counts_and_removes_its_container` | the same `AssertionError`, from `backup_ok` (the backup the restore test needs) |
| `test_P3_S09_T02a_a_count_that_differs_from_the_manifest_fails_the_restore_test` | the same `AssertionError`, from `backup_ok` |
| `test_P3_S09_T03_retention_keeps_the_last_7_days_and_the_first_backup_of_each_month` | `ImportError: cannot import name 'backup' from 'standard.ops'` |
| `test_P3_S09_T03a_the_command_prunes_old_dailies_and_lists_each_deletion` | the same `AssertionError`, from `backup_ok`, after the test planted 6 old backup folders |
| `test_P3_S09_T04_a_corrupted_dump_fails_the_restore_test_with_a_sha256_mismatch` | the same `AssertionError`, from `backup_ok` |

Not shown by this run, because each test stops at its first missing behaviour: the exit code 6, its message, the wait and the
empty `BACKUP_DIR` (T01), the files and `SHA256SUMS` of the backup folder, the counts in `MANIFEST.json`, the `ops.backup` event
(T01), the throwaway container and the `ops.restore_test` event (T02), the failure on a changed count (T02a), the kept set
(T03), the pruning and the `ops.backup_prune` event (T03a), the SHA-256 mismatch before any container is made (T04). The
helpers that read `MANIFEST.json` key-agnostic were checked by a local script on three shapes (nested, flat `schema.table` keys,
a list of objects): each reports no missing table, and each reports exactly the bumped table after `bump`. Owner items (no test,
or the plan is silent): evidence/P3-S09/progress.md.

## Red team round 1 tests (`test_p3_s09_redteam1.py`)

Run on the server clone at commit f1be5f70d6 (`--runxfail`): `7 failed, 1 passed`. Failures against the current implementation
(`standard.ops.backup` as of IMPL `0bec62e`). No labelled container remained after the run.

| Test | Finding | Failure (exception and message) |
|---|---|---|
| `test_P3_S09_RT1_F1_a_writing_command_waits_while_the_exclusive_global_lock_is_held[command0]` (`events apply`) | F1 | `AssertionError: std events apply finished (exit 0) within 10 s while the exclusive global lock was held: a writing command must hold pg_advisory_lock_shared(hashtext('std.global'))` |
| `...[command1]` (`refdata seed`) | F1 | the same message for `std refdata seed` |
| `test_P3_S09_RT1_F2_a_backup_killed_mid_way_does_not_become_the_backup_that_is_tested` | F2 | `AssertionError: std ops restore-test crashed: FileNotFoundError: ... <empty newest folder>/SHA256SUMS` (traceback, no event) |
| `test_P3_S09_RT1_F3_a_restore_test_killed_with_sigkill_leaves_no_container_for_good` | F3 | `AssertionError: the labelled container(s) of the killed run are still there after a later run: ['60e5f39d70d0...']` |
| `test_P3_S09_RT1_F4_prune_deletes_only_folders_that_the_tool_made` | F4 | the folder `20200102-120000` without `MANIFEST.json` was deleted (first run: `FileNotFoundError` on `holiday.jpg`; the test now asserts `is_file()` and fails with `prune deleted a folder named like a backup that holds no MANIFEST.json`) |
| `test_P3_S09_RT1_F4_a_symlink_named_like_a_backup_is_neither_followed_nor_fatal` | F4 | `AssertionError: std ops backup with a symlink named like a backup exited 1: OSError: ... backups/20200102-000000` (rmtree on a symlink) |
| `test_P3_S09_RT1_F5_dumps_are_not_readable_by_other_users_under_umask_022` | F5 | `AssertionError: permission bits for 'other' ...: {'<folder>': '0o755', 'MANIFEST.json': '0o644', 'SHA256SUMS': '0o644', '*.dump': '0o644'}` |
| `test_P3_S09_RT1_F6_an_orphan_in_the_source_fails_the_restore_test_through_the_orphan_check` | F6 | PASSES on the current implementation (it runs the orphan-check, REDTEAM R18). It is a guard: an implementation that skips step 4 of restore-test exits 0 here and fails the first assert. Not in `MUTATE.txt` (not ordered). |

Not tested (no cheap world): the shared lock of `run`, `review pull`, `writeback`, `release`, `entity`, and a real writing command that
changes counts during a backup (the data-changing writers need a source database or a terminal); F1 tests two writing commands.

## Red team round 2 tests (`test_p3_s09_redteam2.py`)

Run on the server clone at commit 43de42bf (`--runxfail`): `4 failed`. Failures against the current implementation
(`standard.ops.backup` after the round 1 fixes). The failure is the missing behaviour in each test.

| Test | Finding | Failure (exception and message) |
|---|---|---|
| `test_P3_S09_RT2_F10_a_killed_waiting_backup_leaves_no_queued_exclusive_request[SIGTERM]` | F10 | `AssertionError: 1 advisory lock request(s) still wait on stdwork 15 s after the waiting std ops backup was killed with SIGTERM: the dead backup's exclusive request stays queued ...` |
| `...[SIGKILL]` | F10 | the same message with `SIGKILL` |
| `test_P3_S09_RT2_F11_the_folder_of_a_backup_killed_mid_dump_is_never_tested_and_is_pruned` | F11 | `AssertionError: the folder of a backup killed mid-dump (no MANIFEST.json) is still there after a later backup ... folders now ['20200315-000000', ...]` (the guard part, restore-test tests the newest complete backup, passes) |
| `test_P3_S09_RT2_F12_a_prune_error_is_recorded_as_an_event` | F12 | `AssertionError: std ops backup exit 1 with a prune error ... wrote no failure event: new ops.backup / ops.backup_prune events []` (output: `PermissionError ... 20200215-000000/sub`) |

Owner items (the plan is silent):

- F11: the rule for the partial folder of a killed backup (age, or a marker file written at start). The test asserts only
  that it is never the backup that restore-test tests, and that prune removes it when it is older than the oldest kept
  complete backup. The folder is made by a real SIGKILL, because redteam1 F4 requires that a folder without
  `MANIFEST.json` that someone else made is kept: only the tool can tell its own partial folder (for example a marker
  file written when the folder is made).
- F12: the plan names no payload key of `ops.backup` or `ops.backup_prune` for a failure. The test accepts a new event of
  either action whose payload text names the folder or says "fail" or "error", and asserts no exit code.
- F10: the plan gives the lock wait as `STD_BACKUP_LOCK_WAIT_S` (default 3600); the test asserts only that a killed
  waiter leaves no queued request within 15 s and that a new `std events apply` then finishes within 60 s.
