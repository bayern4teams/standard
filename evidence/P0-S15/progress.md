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

## Red team fixes (lead default P0-S15-RT (a), MIGRATION-NUM (a))

Graphs: not used (SQL only; read the migration runner, the container fixtures and the red team report).
Tests first: `tests/contract/p0_s15/test_p0_s15_hardening.py` (commit "TEST P0-S15: red team F1-F5"),
all six failed on the then-current code for the finding's reason (server run, 6 failed).

- Migration renamed `0008_public_api_v1.sql` -> `0005_public_api_v1.sql` (still a byte-identical copy of
  `sql/public_api/v1.sql`; unit test path updated). The plan's number 0004 is `legal_form`.
- F1: `entity_name`, `entity_relation`, `external_id` are `WITH (security_barrier)` in v1.sql and the migration.
  The release has not happened (no consumer), so the F1/F4 text went into v1 itself, not a v2/new migration.
- F4: `resolve` is owned by the new NOLOGIN role `std_api_owner` (USAGE on schema `ref`, SELECT on
  `ref.entity_redirect` only); still SECURITY DEFINER with `search_path = pg_catalog`. Created in v1.sql
  with an `IF NOT EXISTS` guard (roles are cluster-wide). Deviation from the plan's SQL text: the plan
  (10-phase-0.md P0-S15) shows neither SECURITY DEFINER nor the owner role; the lead records it (no
  decision-log edit by me).
- F2 + F3: new `stdref/0006_revoke_public_functions.sql` (kept out of the contract file: it is database
  hardening, not the public API): REVOKE EXECUTE FROM PUBLIC on the large-object create/write/delete
  functions and all `pg_advisory*` functions in `pg_catalog`. No std role needs them in stdref
  (`std_admin` is a superuser; the events applier lock is in stdwork), so no grants.
- F5: `docker/refdb/init/01-databases.sql.in` revokes ALL on `postgres` and `template1` from PUBLIC too.
  Runs only on a first init of a data directory (a reused volume keeps the old ACL).
- F6 (statistics views show hidden row counts): accepted, no change (lead default).
- Open: a cached `std-test-refdb-<hash>` volume that already applied `0008_public_api_v1` would fail
  migration 0005 (`public_api` exists). Not checked beyond the server run below.

## Round 3 (lead default P0-S15-RT2 (a))

Graphs: not used (SQL only; read the migration runner, the container fixtures, the red team report).
Tests first: `tests/contract/p0_s15/test_p0_s15_hardening.py` (commit 0eae76b, "TEST P0-S15: round 3
hardening"). A module fixture `old_refdb` starts a refdb after `docker/refdb/init` only, then makes it
look like an old data dir (LOGIN role `std_api_owner`, PUBLIC may connect everywhere) and runs `migrate`.

- F5/N1/N5: `docker/refdb/init/01-databases.sql.in` revokes PUBLIC on every database in `pg_database`
  (so `std`, postgres, template1 too); new `stdref/0007_database_hardening.sql` does the same on an old
  data dir, then grants CONNECT/TEMPORARY to `std_app` and CONNECT to `stdref_reader` on the database it
  runs in. Migration number 0007 = next free (MIGRATION-NUM (a)); the plan's `0007_release_diff` is a name.
- N4: the same migration runs `ALTER ROLE std_api_owner NOLOGIN` (0005 is not edited: it is applied).
- N2: `ALTER ROLE stdref_reader SET idle_in_transaction_session_timeout = '60s'`; `migrate()` sets
  `lock_timeout` (default 10s, keyword argument) after it holds the advisory lock, so a second migrate still
  waits for the first, and a statement that waits for a table lock fails with `MigrationError` naming the
  pid/user/application/state of the sessions holding locks on user tables, and the fix (J11).
  Limit (ponytail comment): the blocked statement has ended when the holders are listed, so every
  lock-holding session is named, not only the true blocker.
- N3: `stdref_reader` `temp_file_limit = '1GB'`, `CONNECTION LIMIT 20` (same migration).
Open: none known. The idle-timeout test asserts the role setting (SHOW as the reader), not the 60 s wait.
