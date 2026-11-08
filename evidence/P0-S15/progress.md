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
