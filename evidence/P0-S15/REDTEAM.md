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
