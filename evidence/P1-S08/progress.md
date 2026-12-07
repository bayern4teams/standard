# P1-S08 progress

## Test writer

Graphs: none used (graphify and graft have no build here, codebase-memory was not needed): the plan
section, `tests/support/`, the P1-S04 and P1-S03 contract tests and `bindings/actions.py` were read
directly.

### STATE (tests finished, 2026-11-12; nothing is running on the server)

Done: `tests/contract/p1_s08/` (`conftest.py`, `p1_s08_world.py`, `test_p1_s08_ch_spike.py` T01-T03,
`test_p1_s08_pg.py` T04 and 3 extras, `test_p1_s08_hostile.py` T05 (5 PostgreSQL + 4 ClickHouse
cases), `test_p1_s08_norewrite.py` T06 (2), `test_p1_s08_files.py` (2), `MUTATE.txt`), line
`P1-S08` in `tests/pending.txt`, `TESTS_FAIL.md`. Ruff clean. Server clone A
(`~/std-run/standard`): run 2 at `295ff4b`, `a-s08-test-2.log`: `20 failed in 59.97s`, all for the
missing behaviour (18 x `std writeback plan: not implemented in this version`, 2 x the file
checks). Probe logs `a-s08-probe-4.log`, `a-s08-probe-5.log`: the test bodies pass against a
hand-written plan (see TESTS_FAIL.md). Left on the server: `~/std-run/probe-s08/`, the logs.
Nothing is left to run. `scripts/verify.sh --cloud --step P1-S08` was not run (lead's rule).

### Choices the plan leaves open (each taken with the simplest reading; the lead may overrule)

1. **Spikes T01-T03 use the generated DDL.** A pure-SQL spike would pass with no code and break
   the "must fail first" rule (a strict xfail turns a pass into a failure). So each spike plans a
   confirmed ClickHouse binding, runs the script as the DBA, fills `std.map_<b>` itself and reads
   the ALIAS columns by name. They check the plan's own expressions: NULL ID for unseen values,
   `nullIf(.., 0)` for ID 0 and `nullIf(.., '')` for status `''`, `SELECT *` leaves out the ALIAS
   columns, `system.columns` shows `default_kind = ALIAS` with types `Nullable(UInt64)` /
   `Nullable(String)` (atomic) and `Array(UInt64)` / `Array(String)` (native array).
2. **`std writeback plan --binding ID`** needs a confirmed binding, a confirmed write mode and a
   confirmed column action, prints the script on stdout and writes the same statements to
   `<folder of .env>/writeback-plans/<db>/<binding>.sql` (`<db>` = `--db` name, lower case, as
   `testpg`). The test compares statements only: comment lines are dropped and white space is
   collapsed (`norm_sql`), so comments, counts and line breaks are free. `writeback-plans/` must be
   git-ignored (test) and `.env.example` gets `SRC_<NAME>_DICT_PASSWORD` (test).
3. **PostgreSQL text.** Mode D = the five statements of the plan in this order: the `ALTER TABLE
   .. ADD COLUMN IF NOT EXISTS` (one statement, two columns), `GRANT SELECT`, `GRANT UPDATE (id,
   status)`, `GRANT UPDATE (<col>)` only when in-place is confirmed, `GRANT TEMPORARY ON DATABASE
   "<source database>"`, and the autovacuum `ALTER TABLE .. SET (autovacuum_vacuum_scale_factor =
   0, autovacuum_vacuum_threshold = 10000)` (the plan's "optional, recommended" line is required in
   mode D, `<chunk_rows>` = 10,000, the default of `apply` in P1-S09). `<app_user>` = `SRC_<NAME>_USER`
   of the `.env`. Mode W: the `ALTER` first and no `GRANT` at all (the autovacuum line is free in W).
   Multi-value (`json_array`) bindings use `bigint[]` / `text[]`.
4. **T04 `apply`.** P1-S09 builds the write, but T04 says `apply` "works" after the DBA script and
   fails before it. Reading: `apply` as the restricted app user exits 0 after the script (nothing
   is mapped yet, so nothing is written; the test also checks the table is unchanged: 30 rows, no ID
   set) and exits non-zero before it, with output that contains the missing column name
   (`skills_std_id`) and `std writeback plan`, leaving the table unchanged.
   P1-S08 must therefore build the check "action confirmed and columns exist" of
   P1-S09 step 1 and make `apply` return 0 when it has nothing to write (see "implementer").
5. **ClickHouse scripts are run by the test as admin**, statement by statement (own splitter that
   respects quotes and `--` comments), after the replacement of the two placeholders
   `<DBA sets>` (CREATE USER) and `<set by DBA>` (dictionary sources) by one password. The
   implementer must keep exactly these two placeholders in the script. The app user of the ClickHouse
   tests is a fresh user with `SELECT` on the source database only, so `plan` may read the source
   catalog (key types of context dictionaries) but must not need more.
6. **Map table columns**: `raw_value`, one `String` column per context key (the keys of
   `context.columns`, e.g. `country`), `entity_id`, `status`, `entity_ids`, `statuses`; dictionaries
   `std.dict_<b>`, `std.ctx_<b>_<name>` and table `std.map_<b>` as in the plan. The test inserts into
   the map with explicit column names (`raw_value`, [`country`], `entity_id`, `status`) and runs
   `SYSTEM RELOAD DICTIONARY std.dict_<b>` and `std.ctx_<b>_<name>` itself. For a chained context
   the context key and the `ch_context_dicts` `name` are the same (`country`).
7. **ClickHouse arrays (D15)**: the `<col>_std_id` ALIAS of a native array column is
   `Array(UInt64)` with `0` for an element with no ID; `<col>_std_status` is `Array(String)` of the
   same length. The test asserts the status only for mapped elements.
8. **T05** takes one kind per position (schema, table, column) of `gen.hostile_identifier`: 5
   PostgreSQL and 4 ClickHouse cases (the schema of ClickHouse is the database, also named by the
   hostile name; it sits in `.env` as `SRC_TESTCH_DATABASE`, and that works for these kinds). The
   column is never `len63`/`len64`; the PostgreSQL table once is `len63`. The test grants the
   app user `USAGE` on the hostile schema itself (the plan grants table rights only). After the
   script it checks column names and types, privileges, the rows and the number of tables.
9. **T06**: PostgreSQL 20,000 rows, `pg_class.relfilenode` before and after the script; ClickHouse
   one insert (one part), names and `bytes_on_disk` of the active parts before and after the script.
   Both first prove that the script added the columns.
10. **MUTATE.txt lists no module and no test.** The table marks no test M, and a module without an
    M test fails the gate (03 §6), so it follows P1-S01 and P0-S02. `writeback/ddl.py` is a core
    module and is then not mutated: see the open questions.
11. **Helpers of P1-S04** (`p1_s04_world`: owner-only commands under a pseudo-terminal, `.env`,
    source servers) are reused through `tests/contract/p1_s08/conftest.py`, which puts the folder
    of the locked P1-S04 tests on `sys.path` (F5), so `pytest tests/contract/p1_s08` works alone.
12. **ClickHouse tests share `std` and `std_dict` of the source server.** Binding IDs repeat in
    every test (each has its own work database), so each test drops database `std` and user
    `std_dict` before and after (with `check_table_dependencies = 0`: an ALIAS column depends on its
    dictionary).

### Open questions for the lead (the plan is wrong or silent; not chosen by the writer)

1. **The plan's ClickHouse DDL does not parse or grant on 26.8.2.7 (found by the probe).** (a)
   `entity_ids Array(UInt64) DEFAULT []` and `statuses Array(String) DEFAULT []` in `CREATE
   DICTIONARY` give `Code: 62 Syntax error ... ]`; no `DEFAULT` on array attributes parses (and `DEFAULT [0]`
   does too). (b) `GRANT SYSTEM RELOAD DICTIONARY ON std.* TO <app_user>` gives `Code: 509 INVALID_GRANT:
   cannot be granted on the database level`; the privilege is global (`ON *.*`), which is broader
   than the plan wants. The step says: if a spike fails, stop and ask the owner. The tests
   run the generated script as it is, so they fail until the script is valid; they do not pick a
   fix. With (a) no `DEFAULT` and (b) `ON *.*` the whole ClickHouse side passes in the probe.
2. Same-table context in a ClickHouse ALIAS: `<ctx exprs>` is `ifNull(toString(<expr>), '')`, but
   the `columns` expressions of 20-phase-1.md are written over the alias `s` (`s."col"`), which does
   not exist inside an ALIAS. The plan does not say how `s.` is removed, so no test covers a
   ClickHouse same-table context (chained context, T03, is covered).
3. Mutation: `writeback/ddl.py` is core but no test is M. Recommend marking T04 (exact PostgreSQL
   statements, fast) M and listing `module src/standard/writeback/ddl.py`; MUTATE.txt is locked,
   so the lead decides.
4. Mode W for PostgreSQL: "executed by the app" does not say by which command (`apply`, or
   `plan` with a flag). The tests only check the mode W text of `plan` and run it themselves.
5. Does the printed plan hold the `.env` key `SRC_<NAME>_DICT_PASSWORD` in mode D? The tests use
   the placeholders only (choice 5).

### What the implementer must know

- CLI: `std writeback plan --binding ID` (file and print, choice 2) and `std writeback apply
  --binding ID`; both are in `cli.py` now as "not implemented" (exit 2). `apply` already calls the
  mode guard (P1-S04).
- `apply` before the script (mode D): non-zero, message names `<col>_std_id` and the command
  `std writeback plan` (the test looks for these two strings only). After the script, as the
  restricted app user (a PostgreSQL login with exactly the grants of the plan, not the table
  owner): exit 0 for a binding with an empty mapping; it must not try DDL in mode D (the user
  could not).
- PostgreSQL script text and statement order: choice 3 and `pg_expected` in
  `tests/contract/p1_s08/p1_s08_world.py`: identifiers in double quotes with `"` doubled; the app
  user is the `.env` user; the database is `SRC_<NAME>_DATABASE`.
- ClickHouse: one script for mode D with all statements of the plan (database `std`, map table,
  dictionary, chained context dictionaries, the ALTER with two ALIAS columns, `CREATE USER IF NOT
  EXISTS std_dict ... HOST LOCAL`, grants). The test runs it statement by statement split at `;`
  outside quotes; use the two placeholders of choice 5 and backtick-quote every identifier (a
  hostile database name goes into `CREATE`/`ALTER` and the `GRANT ON <db>.<table>` of the context
  table; the `DB '..' TABLE '..'` strings of a context dictionary need the same care).
- The script must be valid on 26.8.2.7: see open question 1.
- Tests T01-T03 and T05 read the ALIAS columns as the app's own SQL would: `<col>_std_id`
  `Nullable(UInt64)`, `<col>_std_status` `Nullable(String)`, NULL for unseen values, ID 0 and status
  `''` read as NULL (atomic); arrays: choice 7.
- `.gitignore` gets `/writeback-plans/` (or `writeback-plans/`), `.env.example` gets a commented
  `# SRC_<NAME>_DICT_PASSWORD=` line (the test looks for the text `SRC_<NAME>_DICT_PASSWORD`).

## Implementer

Graphs: not used (graphify/graft have no build here; the plan section, `actions.py`, `cli.py`, `ident.py`, the P1-S08
tests were read directly, with grep).

### STATE

Done: `src/standard/writeback/ddl.py` (plan, apply, PG and ClickHouse statements), `ch_str` in `db/ident.py`, `ch_connect` in
`bindings/actions.py` (reused), `SRC_<NAME>_DICT_PASSWORD` (`config.py`, `.env.example`), `/writeback-plans/` in `.gitignore`,
CLI `std writeback plan --binding`, `tests/unit/test_writeback_ddl.py`. Final commit made.
Server logs: `a-s08-impl-1` (p1_s08 + unit): 471 passed, 1 failed (`test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[unicode-fixed-space]`:
the test's own fixture `CREATE TABLE` fails, ClickHouse code 69, a random Unicode database name too long for a table path; before any
code of ours runs, seed dependent); `a-s08-impl-2` (the same test again, p1_s04 contract, p1_s04 regression): 25 passed.
Nothing is running.

### Choices

1. Lead's ClickHouse fixes: no `DEFAULT` on the array dictionary attributes; `GRANT SYSTEM RELOAD DICTIONARY ON *.*`. The plan file is not edited.
2. Passwords: the script keeps `<DBA sets>` (CREATE USER) and `<set by DBA>` (dictionary sources). Mode W on ClickHouse:
   `apply` replaces `<set by DBA>` with `SRC_<NAME>_DICT_PASSWORD` (new optional `SourceDbSettings.dict_password`; the `.env` key
   regex is lazy so `SRC_X_DICT_PASSWORD` is not the `password` of a block `X_DICT`). Without the key, `apply` stops with the fix.
3. Same-table ClickHouse context: `s.` is removed textually (regex), `j.` without a chained dictionary is refused with the fix.
   Limit: a column named `s` of another table in a subquery is not told apart.
4. `apply` (mode D): missing `<col>_std_id` -> exit 1, message names the column and `std writeback plan --binding N`. Mode W: it runs
   the plan's statements as the app user (PostgreSQL: the ALTER and the autovacuum line; ClickHouse: without CREATE USER and GRANT).
   Columns present: exit 0, "nothing to write" (the mapping write is P1-S09).
5. The autovacuum line (threshold 10000) is in mode W too (the plan lists it as recommended for both; the tests allow it).
6. A ClickHouse context dictionary key type is read from `system.columns` of the context table as the app user, `Nullable`/`LowCardinality`
   removed; limit: a `HASHED` dictionary needs an unsigned integer key.
7. `tests/unit/test_bindings_actions.py`: the "plan is unbuilt" test now checks `undo` (plan is built).

## Test writer fix, 2026-11-12 (T05 ClickHouse random Unicode names)

Defect in `test_P1_S08_T05_clickhouse_hostile_identifiers_survive_the_script[unicode-fixed-space]`: the random Unicode database name could
be too long for ClickHouse (code 69, "max length of table name for database ... is 45"; the limit counts the `%XX`-encoded path, so
multi-byte names leave less room). Fix in `tests/contract/p1_s08/test_p1_s08_hostile.py`: `ch_fit` cuts each generated ClickHouse name
to 60 encoded characters (`CH_ENCODED_MAX`); Unicode, spaces and the fixed hostile names stay (they are shorter than the bound).
The bound 60 is the test writer's choice (database + table + margin inside the 255-byte file name limit); see the server log below.
Proof: `tests/contract/p1_s08/test_p1_s08_hostile.py` on the server, three runs at `771cdde` (logs `b-s09-test-A1`, `-A2`, `-A3`),
all exit 0: `9 passed in 34.36s`, `9 passed in 34.31s`, `9 passed in 35.78s`.

## Red team, round 1 (2026-12-08)

Graphs: not used (#164): no indexed graph project for this cwd; `writeback/ddl.py`, `cli.py`,
`config.py`, `db/ident.py`, `bindings/confirm.py`, all five contract files, `p1_s08_world.py` and
`p1_s04_world.py` were read directly.

Done: contract suite re-run at `099fcc8` (`20 passed in 81.38s`, 0 skipped, solo session,
`~/std-logs/rt-s08-suite-1.log`); clean-clone re-run (`git clone` + `uv sync --frozen`,
`20 passed in 76.23s`, scratch removed); mutation gate for the step (vacuous-pass per #167, fresh
`evidence/P1-S08/mutation.json`); 5 own probes (`redteam/test_rt_p1s08.py`, run by copying into
`tests/contract/p1_s08/` and removing — P0-S16 pattern); RT-ALL-03/04/05/06 and the test-quality
read; `REDTEAM.md` written. Result: 12 PASS, 0 FAIL, 0 LIMIT, 1 OWNER (OWNER-1: mode W ClickHouse
never creates `std_dict`, so its dictionary can never load — design question), 1 DEFERRED (the
full `verify.sh --cloud --step P1-S08`, hours on this box with sibling children running).

Next: nothing for this role until round 2 — re-check OWNER-1 only if the lead routes it back,
and re-run the probes if `ddl.py` changes; `redteam/test_rt_p1s08.py` RT08-03 must be updated
when the mode-W design lands.

Open questions seen by red team: OWNER-1 (mode-W `std_dict` creation and the mode-W privilege
story, 26.8 has no grantable `EXCHANGE TABLES`); test-writer open questions 3 and 4 are still
unresolved and bound into the gate pass and OWNER-1; a `.env` block literally named `<x>_dict`
cannot use `PASSWORD` (lazy `_SRC_KEY` regex, ponytail note) — owner-docs line.
