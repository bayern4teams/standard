# P0-S15 progress

## Test writer + implementer (one context, PROCESS-1)

Graphs: not used (the step is new SQL plus new tests; read the plan, the migration runner, P0-S05
and P0-S13 test helpers directly).

Done: tests T01-T04 (`tests/contract/p0_s15/`), TESTS_FAIL.md.

Open questions (reported to the lead, not guessed):
1. Migration number: the plan says `stdref/0004_public_api_v1.sql`, but 0004 is `legal_form` (#258) and
   0005-0007 are claimed by P2-S04, P2 and P3. Choice used: `0008_public_api_v1.sql`.
2. M marks: T02 and T03 are M, but the step has no Python module, so the mutation gate would fail an
   M test with no module (#167). `MUTATE.txt` lists neither (comment inside).
3. `sql/public_api/v1.sql` vs the migration: the runner applies files from `migrations/`, so the
   migration is a byte-identical copy of `v1.sql`; a unit test checks they match.

## Implementation (done)

Files: `sql/public_api/v1.sql`, `src/standard/migrations/stdref/0008_public_api_v1.sql` (identical copy),
`tests/unit/test_public_api_sql.py` (copy check, catalog check of the reader's rights).
Server run: `tests/contract/p0_s15 tests/unit`: contract 4 passed; unit failures only the two known P0-S13 ones.

Deviations from the plan's SQL (measured):
- The plan's `resolve` fails for `stdref_reader`: `permission denied for schema ref` (T01, T02, T03 failed
  with exactly that on the plan's text, commit "plan SQL verbatim (probe)"). Fix: `SECURITY DEFINER SET
  search_path = pg_catalog`, plus `REVOKE ALL ON FUNCTION ... FROM PUBLIC` before the grant.
- Migration number 0008 (see open question 1).

Known limits, for the red team: `stdref_reader` keeps what PUBLIC has by default in Postgres: USAGE on
schema `public` and EXECUTE on extension functions installed there (pg_trgm, unaccent, vector); no table
or `ref` right. `std_app` has no right on `public_api` (the plan grants none; P1-S05+ use `resolve`,
so a later step must grant `std_app` USAGE and EXECUTE: open question 4). `resolve` is owned by the
migration's role (`std_admin`, superuser), so its body must stay free of dynamic SQL.
