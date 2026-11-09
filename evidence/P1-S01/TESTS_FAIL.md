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
