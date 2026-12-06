# P0-S16 progress

## Test writer

Graphs (#164): graphify queried ("hostile_identifier src_pg src_ch fixtures"): it returned plan
document nodes only (P0-S03, phase-0 sections), no test-support symbols. graft (`graft ask
"src_pg fixture hostile_identifier run_std"`, after its own refresh) found the code:
`tests/support/gen.py::hostile_identifier`, `tests/support/cli.py::run_std`,
`tests/support/containers.py::src_pg`, `src/standard/db/ident.py::pg_ident`. codebase-memory-mcp
not needed. Raw files read: `tests/support/*`, `tests/conftest.py`, the P0-S03 T04 test (CH
escaped-length rule), the P0-S09/P0-S10 RSS measurements, `src/standard/config.py` (SRC blocks,
lower-case names), `src/standard/norm.py::is_blank`, `src/standard/cli.py::PLANNED`,
`migrations/stdwork/0001_core.sql` (source_db, profile_run, profile_column).

Probed in a scratch pytest outside the repository (same locked fixtures): ClickHouse 26.8 needs
`GRANT SELECT ON system.parts` for a non-admin user (else ACCESS_DENIED), `GRANT SHOW COLUMNS`
makes a table visible in `system.columns` without SELECT, `system.query_log` records the user's
`Select`; PostgreSQL `information_schema.columns` lists a table for a user with only REFERENCES
on it, and `SELECT` then fails with InsufficientPrivilege.

Done:

- `tests/contract/p0_s16/p0_s16_profile.py` (helpers: per-test source databases and users,
  generated tables with known distributions, the test's own count SQL, profile readers),
  `test_p0_s16_profile.py` (T01, T02, T06, T07), `test_p0_s16_readonly.py` (T03, T04, T05),
  `MUTATE.txt`; `P0-S16` in `tests/pending.txt`
- `pytest tests/contract/p0_s16 --runxfail -k "not T06"`: all 12 fail on
  `std profile run: not implemented in this version` (exit 2) after their Given passed

- T06 rewritten as an inner `@given` function of the fixtures: as a decorated test function,
  Hypothesis printed the fixture arguments in its falsifying example, `PgServer` passwords
  included (its dataclass pretty-printer ignores `__repr__`). Now only `values=[...]` is printed
- scratch check (outside the repository, same helpers and fixtures): the readers
  (`latest_run`, `profile_rows`, `done_run`, `count_problems`) on hand-written profile rows; the
  SQL counts equal the generator's numbers for PG and CH; the T04 step-2 Givens (denied table
  visible, SELECT refused, other tables readable, no TEMP/CREATE); the CH app user's
  `system.query_log` rows; `expected_shares` on a hand-computed list

- `bash scripts/verify.sh --cloud --step P0-S16` at 4de9882 (seed 2175467049): 8 guards pass,
  343 passed, 41 xfailed (13 P0-S16), 0 failed, 0 deferred; exit 1 only on the mutation gate
  (`[tool.mutmut]` does not select P0-S16-T06; the implementer adds it). A first run with
  `STD_DATA_DIR` exported in the shell failed P0-S01 T02/T03 and two unit tests (the test process
  must set no Settings keys); the passing run used a git-ignored repository-root `.env` (mode 600,
  only `STD_DATA_DIR`) pointing at the seven P0-S07 releases fetched into the scratch folder
  `/tmp/claude-0/-home-user-standard/8955f698-100a-588f-acc6-e18d3e8ab6b0/scratchpad/stddata`.
  Both are left for the lead (removing them needs a yes, B2)
- TESTS_FAIL.md written; TEST commit. Left uncommitted (a TEST commit may not change them):
  `evidence/P0-S16/{verify.json,logs/,t05_testpg_rss.json,t05_testch_rss.json}` (T05 records the
  RSS before its exit-code assertion) and the P0-S03/P0-S05 SQL evidence the run rewrote

Next: nothing; waiting for the lead's check and the answers below.

Open questions (owner or lead; A1: each is a reading the tests take, nothing else chosen):

1. **`--db NAME` case.** 02 §3.2: `NAME` (`[A-Z0-9_]+` in `.env`) "becomes source_db.name in lower
   case". The tests run `std profile run --db testpg` / `--db testch` and expect `source_db.name`
   `testpg` / `testch`, kind `postgres` / `clickhouse`. Options: (a) `--db` takes the name in
   either case (the tests use lower case); (b) only the upper-case `.env` form. Recommended: (a).
2. **Count definitions (T01-T04).** `distinct_count` = distinct non-NULL values (SQL
   `count(DISTINCT col)`, blank strings included); `null_count` = NULL rows; `blank_count` =
   non-NULL rows whose value is blank by `norm.is_blank` (rows, not distinct values; NULLs not
   counted although `is_blank(None)` is true); `row_count_exact` true for PG tables below 10M rows
   and for CH. JSON values are compared as text (`json` has no equality), arrays as whole values
   (`GROUP BY col`, not their elements). Options: (a) accept; (b) the plan defines other counts.
   Recommended: (a).
3. **ClickHouse schema.** `profile_column.schema_name` of a CH column is expected to be the
   database name. The CH database name in T02 is not hostile (it travels as an unquoted `.env`
   value through the locked `write_env`); CH table and column names, and PG schema, table and
   column names, are. PG names are at most 63 bytes (PostgreSQL cannot hold longer, #176), CH
   table names fit the 210-character escaped limit (#177). Options: (a) accept; (b) other.
   Recommended: (a).
4. **T04 reading.** (i) The denied table is expected in `work.profile_run.error` as the literal
   `error: permission denied` plus the table name, with no `profile_column` row for it, the run
   finished (`finished_at` set, status not `running`), every other column profiled with correct
   counts; the exit code and the final status are not asserted. (ii) A table on which a user has
   no privilege at all is not in `information_schema.columns` / `system.columns`, so it could
   never be reported: the second user gets REFERENCES (PG) / SHOW COLUMNS (CH) on it. (iii)
   ClickHouse 26.8 refuses `system.parts` without `GRANT SELECT ON system.parts`; both CH users
   get it (step 3 counts rows there), read as still "only SELECT". The owner's read-only CH users
   (P0-S17, 90-owner-actions §3) need the same grant or a fallback. (iv) T04 runs for PG and CH.
   Options: (a) accept all four; (b) other. Recommended: (a), and add the system.parts grant to
   90-owner-actions §3.
5. **Share denominators (T06).** `json_array_share` and each delimiter share are over the
   distinct non-NULL values (the `profile_column` comment), blank strings included; NULLs are in
   the generated lists. Options: (a) accept; (b) other. Recommended: (a).
6. **Share precision (T06).** No rounding is in the plan; shares are compared to 1e-9 (float
   division stored in `numeric`). Options: (a) accept; (b) the plan names a rounding.
   Recommended: (a).
7. **T05 measurement.** `/usr/bin/time` is not installed in the cloud (owner question 6). T05
   uses the P0-S10 T05 wrapper (`getrusage(RUSAGE_CHILDREN).ru_maxrss`, the number GNU time
   prints). "500 MB" read as 500,000,000 bytes. Run for PG and CH (the plan says "a column"),
   and the run must also report `distinct_count` 2,000,000. Options: (a) accept, follow question
   6's answer; (b) other. Recommended: (a).
8. **T06 cost.** The plan names no pure function, so T06 drives the CLI on PG: one
   `std profile run` per Hypothesis example, 200 examples (profile `ci`). Under mutmut every
   mutant runs it in-process; the gate's 300 s stall rule may be close. Options: (a) keep 200;
   (b) a test-own `@settings(max_examples=…)` (needs owner approval, C5); (c) the plan names a
   pure share function for T06. Recommended: (a), measured at implementation; (c) if the gate
   stalls.
9. **T07 strengthened.** 6,000 distinct values (3x the sample, so a random sample would
   differ), the rows rewritten in another order between the runs, and the `languages` JSON must
   be non-empty with two-letter lower-case keys, positive integer counts and a sum of at most
   2,000. Options: (a) accept; (b) only the equality. Recommended: (a).
10. **T01 discovery checks.** T01 also asserts that exactly the text-like columns are profiled
    (integer, date, integer[], Int32, Nullable(Int32), Date and Array(Int32) columns are absent),
    a second PG schema is included, and the `source_db` row exists. Recommended: accept.
11. **Untested plan rules.** No test covers: `length_p50/p95/max` and the length histogram;
    `suspect_invalid_share` and `bindings/heuristics.py`; the 10M `reltuples` threshold; the PG
    `SET TRANSACTION READ ONLY` and CH `readonly=1` mechanisms (T03 proves no writes, not how);
    `--schema S`; `data_type` text; that no values are stored (step 4). Options: (a) the plan adds
    tests (lengths and suspect share at least); (b) leave to the red team. Recommended: (a).
12. **MUTATE.txt** lists `bindings/heuristics.py` (the step creates it), which T06 does not reach;
    its kill rate then rests on the implementer's unit tests. Options: (a) keep; (b) drop it.
    Recommended: (a).

## Implementer

Graphs (#164): not used. The code base is small; callers and wiring were read directly
(`src/standard/cli.py`, `config.py`, `db/ident.py`, `norm.py`, the P0-S16 tests). F5: lingua was a
declared dependency with no existing use; no existing profile or heuristics module.

Done (code): `profile/discover.py`, `profile/profile.py`, `bindings/heuristics.py`, `std profile
run --db NAME [--schema S]` in `cli.py`, T06 in `[tool.mutmut]`, `tests/unit/test_profile.py`.

Server run (standard-b, `--runxfail`, seed from the run): T01-T07 all 13 pass (10 in 25 s; T05+T06
in 85 s). T05 peak RSS 128 MB (PG) and 111 MB (CH), limit 500 MB.

Choices the plan leaves open (A1: none changes a tested outcome; listed for the lead):

1. `profile_run.status` is `done` when only some tables failed; the denied/failed tables are lines
   `error: permission denied: <schema>.<table>` (any other database error: `error: <first line>:
   <schema>.<table>`) in `profile_run.error`; the command exits 0. `failed` only when discovery or
   the connection fails (error stored redacted, exit 1). Alternative: exit 1 when `error` is set.
2. Length percentiles/histogram (no test covers them; T08 is in the plan table but not in the
   contract tests): weighted once per distinct non-NULL value (like the shares), measured in
   characters, nearest-rank; a rank inside the over-10,000 bucket reports the column's longest
   length. Alternative: weight by row count. Unit tests in tests/unit/test_profile.py.
3. `suspect_invalid_share`: a column counts only if its column or table name matches an entity
   type of the P1-S03 table (`bindings/heuristics.name_entity_types`); a value is suspect if
   `suspect_invalid(value, t)` holds for a matched type t (so `skill` and `field_of_study` never).
   Otherwise 0.
4. `data_type`: information_schema `data_type` for PG scalars; `text[]`, `varchar[]`, `char[]`,
   `json[]`, `jsonb[]` for arrays; the ClickHouse type string as is.
5. Values are read as text: PG `col::text`, CH `toString(col)` (arrays as whole values, #227).
6. Language detection: lingua `from_all_languages()` default accuracy (peak RSS stays far under
   500 MB); undecided values are not counted.
7. A ClickHouse view has no parts, so its `row_count` is 0 (ponytail, plan: system.parts).

## Q4 live acceptance run (live-acceptance unit, 2026-12-05, laptop)

- `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p0_s16 -q`
  (head 9b9edcb): **43 passed in 125.99s**, exit 0. Full log: `~/std-logs/q4-p0s16.log`.
  The suite is self-contained (its own `TESTPG`/`TESTCH` fixture sources, per 03 §10); it does
  not connect to the owner's 10.10.9.41 databases — that live half is P0-S17 T04.
- Zero-write proofs run green: T03 PG (`t03_postgres_write_counters.txt`: `pg_stat_user_tables`
  counters + `information_schema.columns` identical before/after) and T03 CH
  (`t03_clickhouse_query_kinds.txt`: only `Select` in `system.query_log`, write kinds empty);
  T04 proves the SELECT-only users and the denied-table error path for both kinds.
- Evidence written by this run (all committed): `sql/` (6 files), `t04_testpg.json`,
  `t04_testch.json`, `t07_postgres_languages.json`, `t07_clickhouse_languages.json`; rewritten
  `t05_testpg_rss.json` (max RSS 112,664,576 B < 500 MB) and `t05_testch_rss.json`
  (114,929,664 B < 500 MB).
- Source probe for the shared run: `~/std-logs/q4-source-probe.log` — Postgres 5401 `SELECT 1`
  OK (13 tables in schema diffbot), ClickHouse 8101 ping OK (7 tables); both read-only checks
  only. Leftover containers purged after the run.

## Red team (round 1, 2026-12-06)

Graphs (#164): not used — three small new modules plus the cli wiring, read directly.

Done:

- re-ran the step's suite myself at `ecafc1f` (43 passed, 0 skipped) and from a clean clone with
  `uv sync --frozen` at `1b7f913` (43 passed); guards re-run; RT-ALL-01 holds
- 7 probes (`redteam/test_rt_p0s16.py`, run by a temporary copy under `tests/contract/p0_s16/`):
  hostile `%`/`{}`/backslash/SQL-fragment names (PG + CH), a SECURITY DEFINER write fired from a
  discovered view (blocked by the read-only transaction, audit table empty), non-UTF-8/NUL CH byte
  values, sentinel scan for stored values (B6), two concurrent runs + empty + all-NULL tables;
  all green — `REDTEAM.md` (15 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 3 DEFERRED)
- found nothing that fails the step; two LOW findings (whole-run abort on a `%` identifier; stale
  `verify.json` / missing `mutation.json`) and three notes in `REDTEAM.md`

Next: nothing; the two DEFERRED commands (`mutation_gate.py --step P0-S16` deep, wide-schema
timing) and the full `verify.sh --cloud --step P0-S16` are the lead's to schedule.

Open questions (lead or owner):

1. F1: on a `%` (or over-long) PostgreSQL identifier should the table be reported per table (the
   run's own model) or may the whole run abort (current, matches the locked #240 message)?
2. F4: views are profiled and PG views are force-scanned (`count(*)` + GROUP BY over the view
   query); P0-S17 T04 will do that on the owner's databases — accept, or exclude views (plan rule)?
