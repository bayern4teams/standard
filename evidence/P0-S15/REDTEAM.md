# P0-S15 red team, round 1

Verdict: **FAIL** (1 fail). `stdref_reader` cannot read `ref.*`, write `public_api.*`, reach `stdwork` or
take a higher role, and all six views match the plan. But the `external_id` view leaks hidden
`ref.external_concept` rows through error messages (F1). There are also 5 OWNER hardening items.

Commit under test: `40886fd` (contains TEST 2a8c713 and IMPL ab451ff). Server clone C. Graphs: I
read raw files, because the step is SQL only. The codebase-memory hook matched the migration file and
nothing else.

Runs (server, under `flock /tmp/std-heavy.lock`):

- `uv run pytest --runxfail tests/contract/p0_s15 tests/unit` gave **372 passed in 73.30s**
  (`~/std-run/c-s15-rt1.log`; p0_s15: `....`). The 2 P0-S13 unit failures from the HANDOFF entry
  are gone at 40886fd.
- Attack script `~/std-run/rt-s15/test_rt15.py` (scratch, not committed, seed 1515) ran on the
  session `refdb` (pgvector pg17, PostgreSQL 17.11), with `make_world` plus a redirect, a
  deprecated entity, scoped and retired names, and a concept with no mapping. Output is in
  `~/std-run/c-s15-atk1.log` (lines `RT …`).
- `verify.sh` was not run (lead: SPEED-1, verify runs once per phase).

## Findings

| # | Severity | Status | Where | Finding |
|---|---|---|---|---|
| F1 | medium | FAIL | `sql/public_api/v1.sql:22` (same in `0008_public_api_v1.sql:22`) | `public_api.external_id` is not a `security_barrier` view. The reader's qualifier on `c.external_id` / `a.code` is pushed below the join, under the `m.valid_to IS NULL` filter. A cast error then prints values the view hides: concepts with no mapping, and concepts whose only mapping is retired. Fix: `CREATE VIEW … WITH (security_barrier)` on every view that filters (`entity_name`, `entity_relation`, `external_id`). The columns and rows stay as the plan says. The text is the plan's SQL, so if the lead counts this as a plan change it becomes OWNER (#154). |
| F2 | medium | OWNER | `docker/refdb/init/01-databases.sql.in` (role), plan D20b "read-only role" | The reader can **write** to `stdref`: `lo_from_bytea` creates a large object it owns (it can fill the disk). `lo_import` and file COPY are denied. Options: `REVOKE EXECUTE ON FUNCTION lo_create(oid), lo_creat(integer), lo_from_bytea(oid,bytea) FROM PUBLIC` in stdref, or accept the risk. This is a design decision. |
| F3 | low/med | OWNER | `src/standard/db/migrate.py::_LOCK` | The reader can take `pg_advisory_lock(hashtext('std.migrate'))` on `stdref`. `std db migrate` on stdref then blocks until the reader disconnects (a DoS by a read-only consumer, or by an accidental key collision). The applier lock is on `stdwork`, which the reader cannot reach. Options: revoke the `pg_advisory*` functions from PUBLIC in stdref, or give migrate a lock timeout with a clear message. |
| F4 | low | OWNER | `sql/public_api/v1.sql:9`, plan P0-S15 SQL | SECURITY DEFINER is needed: a function called from a view runs as the caller. It does **not** need a superuser owner. Measured: with `public_api.resolve` owned by a NOLOGIN role that has only `USAGE ON SCHEMA ref` and `SELECT ON ref.entity_redirect`, `resolve` gives (1, 3), the views return 5/1/5 rows, and `ref` stays denied to the reader. The deviation from the plan has no `docs/decision-log.md` row (P1), and the plan text still has the broken SQL. |
| F5 | low | OWNER | `docker/refdb/init/01-databases.sql.in:6` | `REVOKE ALL … FROM PUBLIC` covers only stdref and stdwork. The reader can connect to `postgres` and `template1`, and can create TEMP tables in `postgres`. This was not introduced by P0-S15. |
| F6 | info | OWNER | Postgres default | `pg_stat_user_tables` and `pg_class.reltuples` show the reader hidden row counts (`entity_name` 11 rows, of which 5 are public). Accept, or document it as a limit of the contract. |

## Attacks

| ID | Attack | Expected | Observed (excerpt) | Result |
|---|---|---|---|---|
| RT-ALL-01 | Re-run verify.sh | — | not run (lead brief); step tests re-run instead: `372 passed` | n/a |
| RT-ALL-02 | Mutation gate | — | MUTATE.txt lists no module (SQL only; P0-S15-Q (2) is with the lead) | n/a |
| RT-ALL-03 | Claims (D1): "views as the plan", "reader has no ref right", "resolve definer + search_path" | true | `D1-entity rows=5 equal=True` … `D1-contract_version equal=True` (each view equals the admin's own plan SQL on `ref.*`); scoped and retired secret names `count=0`; statuses `[active 3, deprecated 1, merged 1]` (the plan filters none); `RES-def ('std_admin', True, ['search_path=pg_catalog'], ['std_admin=X', 'stdref_reader=X'])` | PASS |
| RT-ALL-04 | Stubs, dead code, silent except | none | diff: SQL, one unit test, pending.txt, docs; none found | PASS |
| RT-ALL-05 | Secrets in diff and evidence | none | `grep -ri password evidence/P0-S15` empty | PASS |
| RT-ALL-06 | Code outside the tested path | none | diff touches no pyproject, uv.lock, hooks or conftest | PASS |
| RT-SEC-04a | Read `ref.*` (all 15 tables), `public.schema_migrations`, `COPY ref.entity_name TO STDOUT` | denied | `permission denied for schema ref` ×16; `permission denied for table schema_migrations` | PASS |
| RT-SEC-04b | Write views: UPDATE, DELETE, TRUNCATE | denied | `permission denied for view entity/redirect/entity_name`; `"entity" is not a table` | PASS |
| RT-SEC-04c | Connect to stdwork | denied | `FATAL: permission denied for database "stdwork"` | PASS |
| RT-SEC-04d | Call functions other than resolve | only harmless | 341 functions in `public` (vector, pg_trgm, unaccent) run for PUBLIC; volatile ones are internal handlers plus `set_limit` (a session setting); `pg_read_file`, `pg_ls_dir`, `lo_import` denied; `lo_from_bytea` **allowed** | F2 |
| RT-SEC-04e | Privilege escalation: SET ROLE std_admin / std_app / pg_read_all_data; CREATE TEMP, CREATE FUNCTION pg_temp, CREATE in public | denied | `permission denied to set role` ×3; `permission denied to create temporary tables in database "stdref"`; `permission denied for schema public`; role is not super, createrole or bypassrls, and has no memberships | PASS |
| RT-SQLI-04 / own-1 | Injection through resolve's argument | treated as data | `resolve('1; DROP TABLE ref.entity')` gives `invalid input syntax for type bigint`; `resolve(NULL)` gives NULL; `-1` and `2^63-1` are returned unchanged | PASS |
| own-2 | search_path and shadowing: `SET search_path = pg_temp, public, public_api; SELECT resolve(b)` | same result; no shadowing | gives 3 (survivor); the reader cannot create in any schema, and views bind by OID. `pg_temp` is not listed in the function's search_path, which is harmless here because the reader has no TEMP | PASS |
| own-3 | Error messages leak hidden rows (`WHERE col::int = 1`, also with seqscan and bitmapscan off) | only visible rows in errors | `entity_name`, `entity_relation`: NullTest filters run first, so only public values appear. `external_id`: `invalid input syntax for type integer: "HIDDENCONCEPT"` (a concept with no mapping) and `"p0s15-948477922"` (retired mapping), both absent from the view (`D1-hidden-concept count 0`) | F1 |
| own-4 | Advisory lock of `std db migrate` taken by the reader | not possible, or harmless | reader `pg_advisory_lock(hashtext('std.migrate'))` OK; admin `pg_try_advisory_lock` = `(False,)` | F3 |
| own-5 | Narrower grant than a superuser definer | plan met with less power | NOLOGIN owner with SELECT on `ref.entity_redirect` only: `NARROW-resolve (1, 3)`, `NARROW-views (5, 1, 5)`, `NARROW-ref permission denied for schema ref` | F4 |
| T03 extra | Load: `resolve` over 200,000 ids | finishes | `(200000,)` with no timeout | PASS |

## Tests checked (L1-L5)

T01-T04 compute their expected values from the generated specs and the plan's rules, not from the
views. T01 checks every `ref` table and every write privilege. T03 runs under a 5 s statement timeout,
and nothing is skipped. No test covers the error-message leak (F1) or large objects (F2). The plan
does not ask for either, so this is not a test FAIL. T02 and T03 are marked M with no mutmut module
(P0-S15-Q (2), the lead's question).

## Round 2

Verdict: **FAIL** (1 fail: F5 is incomplete). F1, F2, F3 and F4 hold. The `std` database is still
open to `stdref_reader`. That database is `POSTGRES_DB` in `docker/refdb/.env.example` and in the
test fixture. Through it the reader can still create large objects, so the F2 disk-fill route
reopens outside `stdref`. Also 1 new OWNER item (N2) and 2 LIMITs.

Commit under test: `4f32b23` (TEST 697102b, IMPL 6170bf7 and 33d1320). Server clone C, synced
fast-forward. Every run used the fresh session `refdb` fixture (`_start_refdb(volume=None)`: new data
dir, init scripts, `std db migrate`). The cached `std-test-refdb-*` volumes were not used or touched.
Graphs: not used (SQL only; read the diffs, the migration runner and the container fixtures).
All runs were under `flock /tmp/std-heavy.lock`, and no `std.test` container was left afterwards.

- `pytest --runxfail tests/contract/p0_s15 tests/contract/p0_s04 tests/unit`: **389 passed in 76.97s**
  (`~/std-run/c-s15-rt2.log`).
- Loads and seed under the revokes: `pytest --runxfail tests/contract/p0_s07 tests/contract/p0_s13/test_p0_s13_seed.py`
  gave **18 passed in 55.50s** (`~/std-run/c-s15-rt2-load.log`). These tests load as `std_app` into a
  second stdref made by `fresh_stdref`, which runs `std db migrate` again on the same cluster. That
  run also exercises the `IF NOT EXISTS` guard on `std_api_owner`.
- Attack scripts `~/std-run/rt-s15/test_rt15b.py` and `test_rt15c.py` (scratch, seed 1515). Their
  output is in `~/std-run/c-s15-atk2.log` and `c-s15-atk2c.log`. The applied migrations were
  `[(1,'core'),(2,'authorities'),(3,'lookup_read_only'),(4,'legal_form'),(5,'public_api_v1'),(6,'revoke_public_functions')]`.
- `verify.sh` was not run (lead brief, SPEED-1).

| # | Round 1 | Round 2 | Evidence (excerpt) |
|---|---|---|---|
| F1 | FAIL | **PASS** | `entity_name`, `entity_relation` and `external_id` have `['security_barrier=true']`. The plan puts the reader's filter above the view (`Subquery Scan on external_id / Filter: ((external_id.external_id)::integer = 1) / -> Hash Join`). Cast errors name only the one visible ID: `F1-visible-ext ['p0s15-566780682']`, and the error shows `"p0s15-566780682"`. Oracles on hidden rows raise no error: `F1-oracle-hidden-concept OK []`, `F1-retired-oracle OK [(0,)]` for the retired `p0s15-948477922`, `F1-divzero-oracle OK [(1,)]`, `F1-retired-name-oracle OK [(5,)]`. The JOIN and LATERAL variants show only the visible ID. |
| F2 | OWNER | **PASS** in stdref | `lo_from_bytea`, `lo_create`, `lo_creat`, `lo_import` (both forms), `lo_put`, `lo_open`, `lowrite`, `lo_unlink`, `lo_truncate` and `lo_export` all give `permission denied for function …`. The reader, `std_app` and `std_api_owner` can still run only the read-side calls (`lo_close`, `loread`, `lo_lseek*`, `lo_tell*`, `lo_get`), which do nothing without an open object. `pg_largeobject_metadata` count is 0. This route is reopened in another database, see F5. |
| F3 | OWNER | **PASS** (advisory route) | `F3-adv-fns-exec`: the reader, `std_app` and `std_api_owner` can each run 0 of the 21 advisory functions. Each call is denied: the 1-arg and 2-arg forms, shared, try, xact and `pg_advisory_unlock_all`. `FOR SHARE`, `FOR KEY SHARE`, and `LOCK … ACCESS EXCLUSIVE / SHARE ROW EXCLUSIVE` on the views give `permission denied for view`. The admin still takes the lock: the hardening test passes, and `std db migrate` ran. The reader can still block migrate in another way, see N2. |
| F4 | OWNER | **PASS** | The role `std_api_owner` is not super, inherit=True, not createrole, createdb, login, replication or bypassrls, and has no password. Nobody is a member of it, and it is a member of nothing. `SET ROLE` and `SET SESSION AUTHORIZATION` to it are denied for the reader and `std_app`. Inside the container (hba `trust`), `psql -U std_api_owner` gives `role "std_api_owner" is not permitted to log in`. It owns only `public_api.resolve(bigint)`. Its only table right is `[('ref.entity_redirect', True, False)]`, and it has no right in stdwork. The function shows `('std_api_owner', True, ['search_path=pg_catalog'], ['std_api_owner=X/std_api_owner','stdref_reader=X/std_api_owner'], 's')`. With `search_path = pg_temp, public, public_api`, `resolve(b)` gives 3. Residual (OWNER, lead bookkeeping): the deviation from the plan SQL (SECURITY DEFINER, owner role, security_barrier) still has no `docs/decision-log.md` row, and `10-phase-0.md` P0-S15 still shows the old text (P1). |
| F5 | OWNER | **FAIL** | On a fresh data dir, `postgres`, `template1` and `stdwork` give `permission denied for database`. But `F5-datacl` shows `('std', None)`, the default ACL, so PUBLIC keeps CONNECT and TEMP. As the reader: `F5-connect std OK`, `F2-lo_from_bytea-in-std OK [(18644,)]`, `F5-temp-in-std OK`, `F3-advisory-in-std OK [(True,)]`. The REVOKE in `docker/refdb/init/01-databases.sql.in` names `postgres` and `template1` but not the `POSTGRES_DB` database (`std` in `.env.example` and in `tests/support/containers.py::_start_refdb`). Fix in the same file: revoke on `:"POSTGRES_DB"` too (00-vars.sh would pass it), or on every database the entrypoint created. **Test gap (FAIL):** `test_P0_S15_F5_reader_cannot_connect_to_postgres_or_template1` checks only those two names, so it passes on this incomplete fix. |

New in round 2:

| # | Severity | Status | Finding | Evidence |
|---|---|---|---|---|
| N1 | medium | FAIL | This is F5 above. The `std` database lets the reader write large objects and temp tables, and take advisory locks. The large objects are disk-fill, the F2 risk again. The advisory locks are per database, so they cannot block migrate on stdref. | see F5 |
| N2 | low/med | OWNER | `std db migrate` waits forever behind a reader that left an ordinary transaction open, for example a notebook or psql without autocommit. A plain `SELECT` through a view holds ACCESS SHARE on `ref.*`. `src/` sets no `lock_timeout`, and the reader has no `idle_in_transaction_session_timeout` (`rolconfig None`). This is an accidental trigger, but closing it needs a design choice: a `lock_timeout` in migrate with a J11 message, a role-level idle timeout, or both. So it is OWNER (#154). | `F3-locks-held-by-reader [('public_api.redirect','AccessShareLock'),('ref.entity_redirect','AccessShareLock'),…]`; `F3-migrate-behind-idle-reader TIMEOUT after 20 s`; `F3-waiting [('std_admin','Lock','relation','ALTER TABLE ref.entity_redirect ADD COLUMN rt15 int;')]`. After the reader's ROLLBACK, the next run gave `rc=0 'stdref: 0 applied'`. This is consistent with the timed-out run's backend finishing once the lock was free; I did not check that separately. The real migrations re-run gave `0 applied, stdwork: 0 applied`. |
| N3 | low | LIMIT | Other resource use by the reader is unbounded, as for any SQL login, and the step's diff does not touch it. `temp_file_limit=-1`, `statement_timeout=0`, `rolconnlimit=-1` with `max_connections=100`, and `pg_notify` is allowed. A sort spills to disk: `Sort Method: external merge  Disk: 3568kB`. Possible fix: role settings or limits for `stdref_reader`. | `RES-temp-file-limit [('-1','0','0')]`, `RES-temp-spill …external merge Disk: 3568kB`, `RES-notify OK` |
| N4 | info | LIMIT | The `std_api_owner` guard in v1.sql is `IF NOT EXISTS … CREATE ROLE`. A role of that name created earlier, for example with LOGIN, is reused unchanged. Only a superuser or CREATEROLE role can create one first, and no std role has CREATEROLE. Possible fix: an `ALTER ROLE std_api_owner NOLOGIN` after the guard. | read from `sql/public_api/v1.sql` |
| N5 | info | OWNER | F5 holds only on a new data dir (progress.md says so). An existing deployment keeps the old database ACLs, and no migration covers `postgres`, `template1` or `std`. | `01-databases.sql.in` runs on first init only |

Tests checked: the 6 hardening tests compute their expectations from the catalog and the findings,
not from the code's output. F2 checks `std_app` too. F4 checks the owner's memberships but not who is
a member of the owner (`pg_auth_members.roleid`). The live state is clean (`F4-members-of-owner []`),
so this is noted, not failed. F5 is the gap above.

Round 2 overall: **FAIL**, 4 pass (F1-F4), 1 fail (F5/N1 and its test), 2 owner (N2, N5, plus the
F4 decision-log residual), 2 limit (N3, N4), 0 deferred.

## Round 3

Verdict: **PASS**. F5/N1, N2, N3, N4 and N5 hold, and nothing in the round-3 diff broke a load or a
seed. 2 new LIMITs (L5, L6) and 1 info (L7) below; the F4 decision-log residual from round 2 stays
with the lead.

Commit under test: `34bb30e` (TEST 0eae76b, IMPL 34bb30e). Server clone C at `34bb30e`, HEAD
checked by the job script. Fresh containers only (`_start_refdb(volume=None)`); the cached
`std-test-refdb-*` volumes were not used or touched. All runs were under `flock /tmp/std-heavy.lock`,
and no `std.test` container was left afterwards (`docker ps` empty at the end of the job).
Graphs: not used (SQL only; read the diff, `migrate.py`, `cli.py::db_command`, the fixtures).
`verify.sh` was not run (lead brief).

- `pytest --runxfail tests/contract/p0_s15 tests/contract/p0_s04 tests/unit`: **397 passed in 93.68s**
  (`~/std-run/c-s15-rt3.log`).
- Loads and seed: `pytest --runxfail tests/contract/p0_s07 tests/contract/p0_s13/test_p0_s13_seed.py`:
  **18 passed in 51.41s** (`~/std-run/c-s15-rt3-load.log`). No `lock_timeout` failure during a real
  load as `std_app`.
- Attack script `~/std-run/rt-s15/test_rt15d.py`: 2 passed in 106.04s, output `~/std-run/c-s15-atk3.log`.
  `test_fresh` uses the session `refdb` (PostgreSQL 17.11). `test_old_data_dir` builds a **real** old
  data dir: the init and migrations 0001-0006 of `4f32b23` (round 2, from `git archive`). It then
  takes over the owner role (`ALTER ROLE std_api_owner LOGIN PASSWORD …`), creates a later database
  `rt_later`, and runs the new **CLI** `std db migrate --target stdref`.

| # | Round 2 | Round 3 | Evidence (excerpt) |
|---|---|---|---|
| F5 / N1 | FAIL | **PASS** | Fresh: `FRESH-reach-stdref_reader ['stdref']`, `FRESH-reach-std_app ['stdref', 'stdwork']`. `std` now `{std_admin=CTc/std_admin}`. Privileges are no wider than needed: reader `stdref` CONNECT only (no TEMP, no CREATE); `std_app` CONNECT+TEMP on `stdref` and `stdwork` only, as the init gave before; `std_api_owner` none. The new test `_reachable` checks every `datallowconn` database, so it now fails on the round-2 gap (L3 shown in HANDOFF: `['std','stdref'] == ['stdref']`). |
| N5 | OWNER | **PASS** | Old data dir before: `OLD-before-reach-stdref_reader ['rt_later', 'std', 'stdref']`, `('std', None)`. CLI migrate: `rc=0 0.2s 'std db migrate: stdref: 1 applied'`, with a reader transaction left open. After: `OLD-after-reach-stdref_reader ['stdref']`, `OLD-after-reach-std_app ['stdref', 'stdwork']`, every other database `{std_admin=CTc/std_admin}`. Re-run: `stdref: 0 applied`. |
| N4 | LIMIT | **PASS** | Role taken over with LOGIN and a password before the migrate. After it: `('std_api_owner', False, -1, None)`, and a login gives `FATAL: role "std_api_owner" is not permitted to log in`. |
| N2 | OWNER | **PASS** | Idle timeout with a real wait: after 70 s, `IdleInTransactionSessionTimeout: terminating connection due to idle-in-transaction timeout`, and the backend is gone (`[]`). CLI behind an open reader transaction, with a pending `ALTER TABLE ref.entity_redirect ADD COLUMN`: `rc=1 10.2s`, `error: stdref migration 0099_rt_probe.sql waited more than 10s for a lock. Sessions holding locks: pid 121 (user stdref_reader, application …, idle in transaction). Fix: ask the owner to commit or roll back, or end the session with SELECT pg_terminate_backend(<pid>) …`. The column and the row 99 are not there (`[(0,)]`). After ROLLBACK: `rc=0 'stdref: 1 applied'`. The same holds behind a `std_app` transaction. No admin, app or reader password appears in stdout or stderr, with or without `--verbose` (`secret-in-output False`). The message lists only lock holders in this database, for the admin who runs migrate. The reader's other, idle session was not listed. |
| N3 | LIMIT | **PASS** | `rolconnlimit 20`: the 21st session gives `FATAL: too many connections for role "stdref_reader"`. `temp_file_limit`: a 30 M row sort gives `ConfigurationLimitExceeded: temporary file size exceeds temp_file_limit (1048576kB)` after 9.5 s. `SET temp_file_limit = '100GB'` gives `permission denied to set parameter`. `std_app` is not limited (`(-1, None)`). `statement_timeout` is still `0`; option (a) did not ask for it. |

New in round 3:

| # | Severity | Status | Finding | Evidence |
|---|---|---|---|---|
| L5 | low | LIMIT | The idle timeout is a USERSET setting, so a hostile reader can drop it: `SET idle_in_transaction_session_timeout = 0` in its session. It can also drop it for every reader session, for good: `ALTER ROLE stdref_reader SET … = 0` or `ALTER ROLE stdref_reader RESET ALL` succeed, because PostgreSQL lets a role set its own defaults. `temp_file_limit` and the connection limit hold (`permission denied`). This is deliberate hostile code, not something the diff uses. Migrate still fails fast behind such a session, through `lock_timeout`, so N2 holds. | `N2-reader-set-idle-0 OK`, `N2-reader-show [('0',)]`, `N2-reader-alter-self-idle OK`, `N3-reader-alter-self-reset-all OK`, then `rolconfig ['temp_file_limit=1GB']`. `N3-reader-alter-self-reset-tfl ERR … permission denied to set parameter`, `…-connlimit ERR permission denied to alter role` |
| L6 | info | LIMIT | The reader controls `application_name`, which the migrate error prints verbatim. So a reader can put its own "Fix:" text into the admin's error message. PostgreSQL keeps `application_name` to printable ASCII, so no new lines are possible. | `application rt. Fix: run DROP DATABASE stdref, idle in transaction` |
| L7 | info | LIMIT | A database created **after** the last `std db migrate` gets PostgreSQL's default ACL, so PUBLIC can connect to it (`rt_later` was open before the migrate). The next `std db migrate` that applies 0007 closes it. Later ones do not, because 0007 runs once. No `src/` path creates a database (grep `CREATE DATABASE`: only the init file). | `OLD-before-reach-stdref_reader ['rt_later', …]` |

Tests checked: the round-3 tests compute their expectations from the catalog and the findings, not
from code output. `test_P0_S15_N2_reader_idle_transaction_timeout` asserts only the role setting
(`SHOW … = '1min'`), not the timeout itself. That matches option (a), and the real 70 s wait above
confirms the behaviour, so this is not a FAIL. The lock-timeout test calls `migrate()`, not the CLI.
The CLI path is covered above. `old_refdb` builds its old state by re-granting PUBLIC. The real
old init of `4f32b23` above gives the same result.

Round 3 overall: **PASS**, 5 pass (F5/N1, N2, N3, N4, N5), 0 fail, 3 limit (L5, L6, L7), 0 owner
(the F4 decision-log row from round 2 is lead bookkeeping), 0 deferred.
