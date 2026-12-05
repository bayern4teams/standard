# P2-S01 tests: failure before the implementation

Run on the server clone at commit 7641b1d60 with `--runxfail` (the step is in `tests/pending.txt`).
Every test fails for the missing behaviour.

| Test | Failure reason |
|---|---|
| `test_P2_S01_T01_suggestion_cannot_be_updated_or_deleted` | `psycopg.errors.UndefinedTable: relation "work.model" does not exist` (the table the step adds) |
| `test_P2_S01_T02_register_stores_the_model_and_records_the_action` | `AssertionError: std model register exited 2: ... argument GROUP: invalid choice: 'model'` |
| `test_P2_S01_T02_same_model_key_twice_fails` | `AssertionError: std model register exited 2: ... invalid choice: 'model'` (the first, valid registration) |
| `test_P2_S01_T02_embedder_over_4000_dimensions_fails` | `AssertionError: no 4,000-dimension message:` followed by the usage error `invalid choice: 'model'` |
| `test_P2_S01_T02_register_is_owner_only` | `AssertionError: exit 2, expected 3:` usage error `invalid choice: 'model'` |
| `test_P2_S01_T03_action_types_of_phase_2_exist` | `AssertionError: work.action_type lacks ['benchmark.final', 'benchmark.run', 'index.build', 'model.register', 'phase.end', 'phase.start']` |

## Round: EXECUTE-2026-12-03 (trgm_threshold)

Local run (this machine, head before 0018): `PYTEST_XDIST_AUTO_NUM_WORKERS=1
.venv/bin/python -m pytest tests/contract/p2_s01/test_p2_s01_trgm_range.py -q` →
`1 failed in 3.49s`. The test fails on the first hostile write: the database still accepts the
row, so `pytest.raises` reports `DID NOT RAISE` — the missing CHECK of owner decision #285
item 11, not an import or fixture error (the `work_db` fixture migrated the DB cleanly).

| Test | Failure |
|---|---|
| test_P2_S01_trgm_threshold_between_0_and_1 | `Failed: DID NOT RAISE CheckViolation` — INSERT of trgm_threshold 1.5 into work.match_policy_version succeeded (no CHECK yet) |

## Round: #294 registry gate off (test writer, 2026-12-05)

| Test | Failure |
|---|---|
| test_P2_S01_T02_register_stores_the_model_and_records_the_action | `AssertionError: \`std model register\` exited 1` — `error: not registered: the confirmation was not 'register model bge-m3'` (typed confirmation still demanded; the helper no longer answers it, #294) |
| test_P2_S01_T02_same_model_key_twice_fails | same first-register failure (`confirmation was not 'register model bge-m3'`) |

`test_P2_S01_T02_embedder_over_4000_dimensions_fails` and
`test_P2_S01_T02_register_is_owner_only` pass in both states (the dims refusal and the 02 §4
no-terminal exit 3 fire before the confirmation point; unchanged assertions).
Red run: `~/std-logs/q1-registry-off-red.log` — `4 failed, 2 passed in 8.27s` (the 2 extra
failures are P2-S06's, see `evidence/P2-S06/TESTS_FAIL.md`).
