# P1-S01 tests fail before the implementation (L3)

Run on the server clone at 22a9c2241 (before any P1-S01 SQL exists): `pytest --runxfail tests/contract/p1_s01`, 5 failed in 3.9 s.
Each test fails for the missing behaviour: the T01-T04 tests stop at the first statement on a table the migration
creates; T05 stops at the missing grant. The fixtures (`refdb`, `work_db`) ran without error.

| Test | Failure |
|---|---|
| T01 | `psycopg.errors.UndefinedTable: relation "work.source_binding" does not exist` |
| T02 | `psycopg.errors.UndefinedTable: relation "work.source_binding" does not exist` |
| T03 | `psycopg.errors.UndefinedTable: relation "work.source_binding" does not exist` |
| T04 | `psycopg.errors.UndefinedTable: relation "work.match_policy" does not exist` (after the 12 types were read from `ref.entity_type`) |
| T05 | `psycopg.errors.InsufficientPrivilege: permission denied for schema public_api` (as `std_app`) |

## Round 2 — owner F1/F2 tests (migration 0018, pending)

Local run (this machine, head before 0018): `PYTEST_XDIST_AUTO_NUM_WORKERS=1
.venv/bin/python -m pytest tests/contract/p1_s01/test_p1_s01_migration_0018.py -q` →
`3 failed in 75.66s`. Each test fails on the first hostile write: the database still accepts the
row, so `pytest.raises` reports `DID NOT RAISE` — missing behaviour, not an import/fixture error
(the `work_db` fixture migrated the DB cleanly in all three).

| Test | Failure |
|---|---|
| test_P1_S01_F1_valid_to_not_before_valid_from | `Failed: DID NOT RAISE CheckViolation` — INSERT with valid_to (2025-12-31) < valid_from (2026-01-01) succeeded (RT-STEP-1) |
| test_P1_S01_F2_raw_variant_binding_must_match_value | `Failed: DID NOT RAISE any of (IntegrityError, RaiseException)` — raw_variant of binding A pointing at value of binding B succeeded (RT-STEP-2) |
| test_P1_S01_F2_part_value_ids_must_exist | `Failed: DID NOT RAISE any of (IntegrityError, RaiseException)` — raw_cell part_value_ids `{value_a,999999}` with no observed_value 999999 succeeded (RT-STEP-2) |
