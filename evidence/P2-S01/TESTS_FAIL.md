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
