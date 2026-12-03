# P3-S10 progress

## Test writer

Graphs: codebase-memory-mcp symbol lookups were shown by hooks (env vars, `refdb_loaded`, `_header_probe`);
the code was read directly (the step adds no code; the tests reuse the world files of P3-S01 to P3-S07).

Done: `tests/contract/p3_s10` with T01 (marker `review`), T02, T03 (10 parametrized cases), T04 (marker
`full_verify`, owner-gate-blocked), `MUTATE.txt` (no M test, no module), `P3-S10` in `tests/pending.txt`.
Server run done (`TESTS_FAIL.md`): T01 and T02 pass on the current code, T03 fails in 3 of 10 cases (superuser TRUNCATE of
`write_history`, `suggestion`, `match_policy_version`), T04 not run. TEST commit made. Next: the implementer. Nothing is skipped; no test needs the embedder,
the reranker or the decision model. Blocked by an owner gate: T04 only (G-SRC, the mechanism of P0-S17 T04:
`pytest.fail` with the gate message while the repository's `.env` has no `SRC_<NAME>_*` block; also cannot
pass while the models are unavailable, C5 text in `p3_s10_world.py`, review date 2026-11-30).

### Owner items (the plan is silent or contradicts itself; the test uses the smallest reading, or has no test)

1. T01 world. The plan says the assertion of P3-S04 T01 holds "on the full `refdb_loaded`". A test must not
   change that cached volume (reused across sessions; P0-S17 T01 reads its active releases), and a template
   copy of it needs more than the free disk. T01 therefore runs on a fresh stdref with the generated CIP
   release of the TOUCHING case of P3-S04 (real file format). Not a weaker assertion, a smaller world.
2. T01 and `std release daily`. The plan (P3-S01 step 4) says the job runs fetch, load, diff, impact, apply and
   `std review push`; `release/daily.py` stops after the load (its `ponytail:` comment). P3-S10 T01 says "then
   a full impact and apply", so the test runs `std release diff`, `impact` and `apply` itself after the job. If
   the job is later wired to chain them, the explicit `diff` after an applied release will fail: ask which of
   the two the plan means.
3. T01 forcing. "Forced by a generated new version folder": read as P3-S01 X09 does: a folder on disk that is not
   loaded, the probe saying "unchanged" (MANIFEST.json records the `Last-Modified` a local server answers
   through the seam `STD_TEST_SOURCE_URL_CIP2020`). The job must load it (status `validated`) and make no GET.
4. T02 "4 dates": t0+ (after the run), t1+ (review), t2+ (merge), t3+ (split). The review is the test's own SQL
   (as P3-S07 T04). Answers are key-agnostic. At t2+ the test asks for E2 and E3 both (as P3-S07 T04; P3-S05
   moves the mapping to E3 and the P3-S07 table says "E2 written, survivor E3"). At t3+ the test asks only for
   the split event in the answer (the mapping is `needs_review` with that event, and CHECK forces `entity_id`
   NULL): the plan does not say whether the answer shows the new entities (candidates) or E3 (survivor). No test.
5. T02 split picks: E3 has two planted names and, after the merge, the concepts 03.0101 and 02.0101 (P3-S05 moves
   E2's concept to E3). The dialogue is that of P3-S06 (owner item there).
6. T03 `UPDATE` on `value_mapping`: closing the current row by setting `valid_to` is what merge, split and
   review do (migration `value_mapping_close_only`), so the plan's "UPDATE fails" cannot mean it. The test tries
   every other UPDATE (a content column, `entity_id`, changing or re-opening a closed row). If the plan means
   closing too, it contradicts P3-S05.
7. T03 error text: `permission denied`, `append-only` or `only closing` (the messages of the grants and of
   `work.forbid_change` / `value_mapping_only_close`). A plain `TRUNCATE` of the superuser stops on foreign keys
   before the rule, so as `std_admin` the test asks `TRUNCATE ... CASCADE` (P0-S04 T04, #181). "As std_admin" is
   read as the superuser role of `work_db.admin_url()`.
8. T04: `tests/acceptance/` does not exist, and `verify.sh --acceptance` runs `pytest tests/acceptance -m
   acceptance`, so the run cannot pass (pytest exit 4). The plan says the acceptance "runs `release daily` in
   check-only mode and `orphan-check` against the owner's real reference DB" but defines no check-only mode
   (`std release daily` has `--dry-run`, which checks nothing; `std refdata check` is the probe), names no
   assertion, and the acceptance tests are test code that an implementer may not write. No acceptance test is
   written (A1). T04 asserts that the acceptance suite ran at least one test. Decide: what "check-only" means
   and who writes those two tests.
9. T04 also fails while any `gpu` test fails (models not available) and writes `evidence/full/verify.json`.
10. No test for the other items of the lead's list (docs, graphs, backups): the plan's P3-S10 table has four tests.

## Implementer (IMPL P3-S10)

Graphs: not used (the guards were found by grep in `src/standard/migrations/stdwork`; one small change). Done: migration
`stdwork/0017_records_no_truncate.sql` adds `BEFORE TRUNCATE` statement triggers (`work.forbid_change()`, as
`decision_event_no_truncate` in 0001) on `write_history`, `suggestion` and `match_policy_version`. Server runs: p3_s10 T03
10 passed; p3_s10 whole (--runxfail) 12 passed, T04 failed on G-SRC (owner gate, untouched); p0_s05 6 passed; p0_s04 8 passed.
The new migration changes the refdb cache key: the next server run that needs `refdb_loaded` builds a new ~40 GB volume.
Open: T04 stays blocked (owner items 8 and 9 above); `full_verify` tests are excluded from `verify.sh --cloud`.

## Red team (round 1)

Graphs not used (catalog SQL). Done: re-run of p3_s10 (12 passed, T04 G-SRC), own SQL on a scratch postgres:17 with stdwork 0001 to 0017,
`REDTEAM.md` written. Finding F1 (medium): `write_history_key` has no TRUNCATE guard. Next: lead decides F1 (plan list of T03).

## Round: EXECUTE-2026-12-03 (F1)

Test writer (owner decision #285 item 8, batched into stdwork migration 0018). Graphs not used: single-table guard; the mechanism was read in `0017_records_no_truncate.sql` and `0001_core.sql` (`work.forbid_change`), the style copied from `test_p3_s10_records.py` (T03, the 0017 test) and `test_p1_s01_migration_0018.py`.
- Done: `tests/contract/p3_s10/test_p3_s10_truncate_history.py` — `test_P3_S10_F1_write_history_key_truncate_refused`: plants one `write_history_key` record (batch + key row, the 0009 shape), asks `TRUNCATE` plain and `... CASCADE` as `std_admin` — both must fail with the rule's own text (`append-only table write_history_key: TRUNCATE is not allowed (design.md D35)`, a `RaiseException` as in `test_P2_S01_T01`), rows unchanged afterwards. `P3-S10` added to `tests/pending.txt`; failure row appended to `TESTS_FAIL.md`.
- Proof run (local, head before 0018): `1 failed in 4.01s` — `Failed: DID NOT RAISE RaiseException`: the table is still truncatable (F1 open, missing behaviour, not a fixture error). Log: `~/std-logs/q1-p3s10-test.log`.
- Next: IMPL commit adds `write_history_key_no_truncate` to 0018 and removes the pending line.
- Open questions: none.
- Lint wrap of 2026-12-03, E501 in RT-derived fixture string, behavior byte-identical.
