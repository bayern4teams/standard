# P3-S10 tests: result before the implementation

Run on the server clone at commit 2373cb8 (`srv-test.sh`, `--runxfail -q -p no:randomly`, one file per run; the step is in
`tests/pending.txt`). T04 (marker `full_verify`) was not run: it runs `verify.sh --acceptance` and is owner-gate-blocked (G-SRC).
No test needs the embedder, the reranker or the decision model, so nothing is skipped. The phase-3 exit adds no code: the
steps S01 to S09 are built, so T01 and T02 test behaviour that exists and pass. Only T03 finds missing behaviour.

| Test | Result on the current code |
|---|---|
| `test_P3_S10_T01_x3_1_a_daily_release_import_changes_no_mapping_without_a_decision_event` (`review`) | passes (1 passed, 32 s, with the Argilla stack): `std release daily` loads the generated CIP folder (`validated`, no GET), then diff, impact, apply change 0 mappings, and the Argilla decisions make mappings with one `review.approve` event per value |
| `test_P3_S10_T02_d33_run_review_merge_split_and_the_point_in_time_answers_at_four_dates` | passes (1 passed, 12 s): run, review, merge and split work and `std entity at` answers at the four dates |
| `test_P3_S10_T03_...[decision_event-std_app]`, `[decision_event-std_admin]`, `[write_history-std_app]`, `[value_mapping-std_app]`, `[value_mapping-std_admin]`, `[suggestion-std_app]`, `[match_policy_version-std_app]` | pass (7): the grants of `std_app` and the triggers refuse every `UPDATE`, `DELETE` and `TRUNCATE`; the error text is the rule's |
| `test_P3_S10_T03_...[write_history-std_admin]` | `Failed: as std_admin: 'TRUNCATE work."write_history" CASCADE' did not fail` (the superuser can empty the table: no `TRUNCATE` trigger) |
| `test_P3_S10_T03_...[suggestion-std_admin]` | `Failed: as std_admin: 'TRUNCATE work."suggestion" CASCADE' did not fail` (same) |
| `test_P3_S10_T03_...[match_policy_version-std_admin]` | `Failed: as std_admin: 'TRUNCATE work."match_policy_version" CASCADE' did not fail` (same) |
| `test_P3_S10_T04_full_verify_acceptance_passes_with_zero_skipped` (`full_verify`) | not run by an agent. Owner gate G-SRC: fails with `G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: ...` until the owner adds the block. It also cannot pass while `tests/acceptance/` does not exist and while the models are unavailable (owner items 8 and 9 in `progress.md`) |

The missing behaviour of T03 is a `BEFORE TRUNCATE` statement trigger (`work.forbid_change()`) on `write_history`,
`suggestion` and `match_policy_version`; `decision_event` (0001) and `value_mapping` (0004) have one. The three UPDATE/DELETE
rules are in place on all five tables. With `P3-S10` in `tests/pending.txt`, a passing test is a strict xpass in a normal run:
the implementer removes the line in the last commit.

## Round: EXECUTE-2026-12-03 (F1)

Local run (this machine, head before 0018): `PYTEST_XDIST_AUTO_NUM_WORKERS=1
.venv/bin/python -m pytest tests/contract/p3_s10/test_p3_s10_truncate_history.py -q` →
`1 failed in 4.01s`. The test fails on the hostile write itself: the planted row is verified
first and the `work_db` fixture migrated the database cleanly, so this is the missing behaviour
(owner decision #285 item 8), not an import or fixture error.

| Test | Failure |
|---|---|
| test_P3_S10_F1_write_history_key_truncate_refused | `Failed: DID NOT RAISE RaiseException` — `TRUNCATE work."write_history_key"` succeeded as `std_admin` (no TRUNCATE trigger; REDTEAM round-1 F1) |
