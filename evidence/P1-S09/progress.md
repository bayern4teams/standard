# P1-S09 progress

## Implementer

### STATE (2026-11-12)

- Done: migration `0009_write_history.sql`, `src/standard/writeback/pg.py`, `ddl.apply` calls it, `--chunk-rows` and exit 4 in
  `cli.py`, unit tests `tests/unit/test_writeback_pg.py`.
- Server clone B at `8ec1a07`: `b-s09-impl-1.log` (`tests/contract/p1_s09 tests/unit`): `488 passed in 212.57s`, exit 0.
  Regression `b-s09-impl-2.log` (`p1_s08`, `p1_s04`): `35 passed in 95.13s`, exit 0.
- Running: nothing after `b-s09-impl-2`. Next: guards, final commit (removes the `P1-S09` line of `tests/pending.txt`).

Graphs (E1): not used for lookups (graphify/graft not needed; the code to reuse was found with grep and `codebase-memory` hits).

### Choices (the plan or the lead left them open)

1. Migration number 0009 and grants as the lead decided (SELECT, INSERT on the three tables, UPDATE on `write_batch` and
   `write_history_key`).
2. B (the block count) is `pg_relation_size / block_size`, not `relpages` (a stale or never-run ANALYZE would give a wrong B);
   the blocks per chunk use the plan's formula from `relpages` / `reltuples` (100 rows a block if the table was never analyzed).
   Mode W runs `ANALYZE` on the table first; mode D leaves it to the DBA.
3. The chunk plan (`blocks`, `per_chunk`, `total`) is stored in the payload of the `writeback.apply` event, because a resumed
   batch needs the same ranges and `write_batch` has no column for them. A batch is resumed when the binding has a `running` or
   `waiting_vacuum` `id_status` batch; its `chunk_rows` wins over `--chunk-rows`.
4. The mapping is written to `write_history_key` before any UPDATE and `std_map` is always filled from those rows (also on a
   resume), so a mapping change between crash and resume does not mix two mappings in one batch.
5. A context-keyed UPDATE uses a correlated subquery over the same row (`s`, found by `ctid`) with the binding's join, as the plan's
   "context subquery". `rows_updated` per key comes from `UPDATE .. RETURNING` in a CTE, grouped.
6. Mode D polls with `pg_stat_force_next_flush()` first (PostgreSQL 15 or later) so the statistics are current.
7. An exception other than the vacuum timeout leaves the batch `running` (no `failed` is written); one advisory lock per binding
   stops two `apply` from running at once. A binding with an empty mapping gets a batch with 0 chunks and is `done` at once.
8. Multi-value with context: a cell gets the context of its first part; an unclear cell the empty context (`ponytail:` in code).
9. ClickHouse `apply` still only checks the columns (P1-S11).

## Test writer

### STATE (tests finished, 2026-11-12; nothing is running on the server)

- Done: `tests/contract/p1_s09/` (`conftest.py`, `p1_s09_world.py`, `test_p1_s09_apply.py` T01 T02 T03 T06 + survivor,
  `test_p1_s09_vacuum.py` T04, `test_p1_s09_multi.py` T05, `test_p1_s09_scale.py` T07 T08, `test_p1_s09_migration.py` 4 extras
  (8 cases), `MUTATE.txt`), line `P1-S09` in `tests/pending.txt`, `TESTS_FAIL.md`. 17 test cases (T04, T05, T07, T08 one each; the rest as listed); ruff clean; guards exit 0.
- Server clone B (`~/std-run/standard-b`): `b-s09-test-3.log` at `f06f3d5`: `17 failed in 46.59s`, T08 again `b-s09-test-4.log`
  at `1fc6494`: all for the missing behaviour (see `TESTS_FAIL.md`). Probes `b-s09-probe-1.log`, `b-s09-probe-2.log` (passed).
- Left on the server: the logs, and two untracked probe files `tests/contract/p1_s09/probe_s09_*.py` in clone B (not collected).
- Next: nothing.

Graphs (E1): not used (the plan section, the P1-S06 and P1-S08 test helpers, the stdwork migrations and `p1_s04_world` were read
directly).

### Choices the plan leaves open (each taken with the simplest reading; the lead may overrule)

1. **Stdwork is planted by SQL, `std run` is not used.** `prepare` (P1-S08 helper: profile, suggest, set-context, confirmed binding,
   write mode, action) gives the real binding; the test then inserts `observed_value`, `raw_variant` (or `raw_cell`) and
   `value_mapping` itself (explicit `value_id`s, `OVERRIDING SYSTEM VALUE`), as `std run` would have written them: P1-S06 and its
   matcher are not under test and would need reference data. States rotate over `resolved` (3 of 7), `needs_review`, `ambiguous`,
   `unresolved`, `invalid`; blanks are `invalid`; every fifth value also has an older closed mapping (a different entity), so only the
   current mapping may be written. Entity IDs are plain numbers (no refdb row needed, `public_api.resolve` returns an unknown ID as it is).
2. **The DBA script is always run first**, in both modes (`std writeback plan` then the admin runs it), so `apply` never needs DDL and the
   tests do not depend on P1-S08's mode W reading. Mode W tests use the server's admin as the app user (it may VACUUM, own the
   table); mode D (T04) uses a login role with exactly the grants of the plan. The tests run `ANALYZE public.t` as the DBA after the
   script, so `pg_class.relpages/reltuples` are set (the plan says "after ANALYZE" and does not say who runs it).
3. **Fixture** `public.t (id bigint PK, skills text, company_id int, country text, note text)`, `public.company (id, website, city)`.
   T01: 200,000 rows over about 300 raw spellings (case and padding variants, four hostile values with quote, tab, backslash and
   Unicode, two blank spellings, 1% NULL), 25 companies (some NULL website or city, 3% NULL `company_id`, 2% an ID with no company),
   5 countries (one NULL); context = `country` (`s."country"`), `domain` (`j."website"`), `city` (`j."city"`) and a `LEFT JOIN`,
   confirmed through `std bindings set-context`. T02, T03, T06, T09: no context. NULL context parts are JSON null (plan, P1-S02).
4. **Oracle (L2)**: read from stdwork after planting (`raw_variant` -> `observed_value` -> current `value_mapping`): the ID only for
   `resolved`, status `resolved | needs_review | ambiguous | invalid`, `unresolved` written as `needs_review` (step 2). Each source row is
   compared by the test's own join of `t` to `company` (not the binding's SQL text).
5. **T02**: the table of 100,000 rows has a 60-byte filler column so the two new columns are a realistic share of the row width. The
   test runs `VACUUM public.t` after `apply`, compares `pg_relation_size` with the size after the DBA script and checks that every row is
   written (otherwise the bound passes on a table nothing touched). Probe: a hand-made chunked update gives 1.236x.
6. **T03**: `STD_TEST_CRASH_AFTER_CHUNK=3` is read as "the process dies after chunk 3 is committed and counted": exit non-zero,
   one `write_batch` row in `running` with `chunks_done = 3` and `chunks_total >= 5` (the test uses `--chunk-rows 3000` on 30,000 rows),
   some but not all rows written. The second `apply` must resume the same batch (still one row, `done`, `chunks_done = chunks_total`,
   `finished_at` set). The exit code of the crash is not named by the plan; the test only wants non-zero.
7. **T04**: the table has autovacuum off (`ALTER TABLE .. SET (autovacuum_enabled = false)` as the DBA after the script), 20,000 rows,
   `--chunk-rows 2000`, `STD_AUTOVACUUM_MAX_WAIT_S=10`: exit 4, `elapsed >= 10 s`, one batch in `waiting_vacuum` with
   `1 <= chunks_done < chunks_total`, and the message holds `autovacuum has not cleaned <..t..>;`, `DBA can lower its autovacuum
   thresholds`, `see plan output` and `re-run apply to resume` (the plan's text; `<t>` may be `t`, `public.t` or quoted). The
   resume after a vacuum is not tested (the batch would wait again unless autovacuum runs).
8. **T05**: a `text` column of JSON arrays, binding format `json_array`; ten part values (one state each, incl. `unresolved` and
   `invalid`), 112 cells of 1 to 4 parts with repeats, 8 unclear cells (`[["a"],"b"]`, `not json [`, `{"a": 1}`, `[1, {"x": 2}]`, each
   twice). Expected: `bigint[]` with NULL for every part that is not `resolved`, `text[]` of the same length; unclear: `{}` and
   `{needs_review}`. `raw_cell.occurrences` and `part_value_ids` are planted as P1-S02 writes them.
9. **T06** reads `n_tup_upd` of the source table after every session of the database has ended (statistics are flushed when a
   backend ends): first `apply` = exactly the number of rows that have a value (each row updated once), `sum(rows_updated)` of
   its `write_history_key` rows equals it; the second adds 0 and any new batch has `rows_updated` 0 in total and status `done`. The plan
   does not say whether a no-change apply writes a batch row: both readings pass.
10. **T07** records one JSON file with the samples taken once a second on its own connections (`chunks_done`, `n_dead_tup`, size,
   time), in `$STD_TEST_EVIDENCE_DIR` or the test's temporary folder, and prints one summary line; it passes on the equality of T01
   (1,000,000 rows, `--chunk-rows 10000`, about 1,800 distinct spellings, no context). The measurement is run by the lead with the
   implementation (`-s` shows the line).
11. **T08**: 100,000 rows with the T01 context, `--chunk-rows 2000`; a thread inserts 10,000 copies of existing (value, company,
   country) combinations in 20 batches while the batch is `running`, so every new row has a mapping. After the first `apply`: exit 0,
   no wrong row (a row is written or `(NULL, NULL)`), at least one insert batch ran while the batch was `running`; after a second `apply`
   every row of the 110,000 equals the oracle (plan: "rows added after the run are written by the next apply").
12. **Extras beyond the table** (from the step text; each fails today): the survivor rule (`public_api.resolve`: three entities
   `a` merged into `b` merged into `c` planted in refdb and removed again; every ID is written as `c`); the migration (columns and
   types of the three tables, defaults, `std_app` rights `SELECT`, `INSERT`, `UPDATE`, the `CHECK`s of `kind` and `status`,
   `write_history` append-only, `write_history_key` no delete and only increases of `rows_updated`).
13. **No test for the guard** "greps `src/standard/writeback/` for `CREATE TABLE AS`, `VACUUM FULL`, `CLUSTER`, `pg_repack`,
   `SET DATA TYPE`, `TRUNCATE`": it has no failing first state (no hit today), so it would break L3, and the plan calls it a guard.
14. **MUTATE.txt lists no module and no test** (the table marks no test M), as for P1-S06 and P1-S08.

### Open questions for the lead (the plan is wrong or silent; not chosen by the writer)

1. **Migration number.** The plan says `stdwork/0005_write_history.sql`; 0005, 0006 and 0007 exist. The implementer takes the next
   free number (0008), as P1-S01 and P1-S03 did (decision #179). The tests read the tables, not the file name.
2. **Grants.** The tests need `std_app` to have `SELECT`, `INSERT` on the three new tables and `UPDATE` on `write_batch` and
   `write_history_key`. The plan names no GRANT (0004 grants per table; the pattern is the same).
3. **Mutation.** `writeback/pg.py` is core and no test is M. Recommend marking T01 and T06 M and listing
   `module src/standard/writeback/pg.py`. `MUTATE.txt` is locked: the lead decides. Every test of this step needs the containers
   and runs minutes, so the gate budget matters.
4. **Resume reuses the batch** (choice 6) is a reading of "the next apply resumes from `chunks_done`".
5. **P1-S08 mode W.** `apply` in mode W for PostgreSQL runs the ALTER itself (P1-S08 choice 4); this step's tests never rely on it.

### What the implementer must know

- CLI: `std writeback apply --binding ID [--chunk-rows N]` (today `apply` has no `--chunk-rows` and writes nothing). Exit codes:
  0 done, 4 `waiting_vacuum` (T04). Test seams in the environment: `STD_TEST_CRASH_AFTER_CHUNK=N` (stop the process hard after chunk N
  is committed and `chunks_done` is N), `STD_AUTOVACUUM_MAX_WAIT_S` (seconds; default 1800).
- Tables read: `work.raw_variant`, `work.observed_value`, `work.value_mapping` (`valid_to IS NULL`), and for multi-value `work.raw_cell`
  with `part_value_ids` and the parts' current mappings. The planted rows have all five states, closed older mappings, NULL context
  parts (JSON null, compare with `jsonb_build_object(k, (expr)::text)`), blank values (`norm_value ''`), hostile raw values (quote,
  tab, backslash, Unicode) and raw values that differ only in case and padding (distinct `raw_variant` rows, one value).
- Written: `<col>_std_id` is NULL unless the state is `resolved`; status text `unresolved` -> `needs_review`; an entity merged away is
  written as its survivor (`public_api.resolve`). Rows with a NULL value stay (NULL, NULL), and so does a row whose (value, context)
  has no raw variant.
- Arrays (T05): `bigint[]` / `text[]` one element per part, NULL for a part that is not `resolved`; unclear cell: `{}` and
  `{needs_review}`.
- New tables (`write_batch`, `write_history_key`, `write_history`) as in the plan, `write_batch.chunks_total` set when the batch
  starts and `chunks_done` after each chunk's commit (T03, T04 read both while `running` or `waiting_vacuum`); one batch row per
  `apply` start, except that a resumed `apply` continues the batch (T03). `write_history_key.rows_updated` sums to the number of rows
  updated by the batch (T06).
- T02 needs plain `VACUUM` between chunks in mode W (probe: 1.236x with it; without it the size doubles).
- A mode D table with autovacuum off must reach `waiting_vacuum` after chunk 2 or 3 (dead tuples reach N); T04 polls nothing itself.
- The tests need nothing from `standard.*`; they run the plan's script as the DBA, so `apply` adds no column.

## Red-team fixes (evidence/P1-S09/REDTEAM.md, implementer, 2026-11-13)

### STATE

Done and committed: RT-3, RT-2, RT-5, RT-1, RT-7 (one commit each). Not done on purpose: RT-6 (below), RT-4 and RT-8 (owner questions).
Regression tests: `tests/regression/p1_s09`, `p1_s10`, `p1_s11`; they pass on the server (`b-rtfix-2.log`: 7 passed).
The final run (log `~/std-run/b-rtfix-3.log`, exit file `b-rtfix-3.exit`) may not have started: stopped for the usage limit.
Exact next command: `std-server run 'cat ~/std-run/b-rtfix-3.exit; tail -n 30 ~/std-run/b-rtfix-3.log'`; if no such file, run once:
`tests/regression tests/contract/p1_s09 tests/contract/p1_s10 tests/contract/p1_s11 tests/contract/p1_s12 tests/contract/p1_s04 tests/unit`
(`-p no:randomly --runxfail`, under `flock /tmp/std-heavy-2.lock`), then the guards `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"`.
Graphs: not used (the fixes sit in four known functions of REDTEAM.md); raw files read.

| Finding | Before (`b-rtfix-1.log`, tests only) | After (`b-rtfix-2.log`) |
|---|---|---|
| RT-3 | 446 rows loaded as `alpha one` hold `gamma one` and the other entity's ID | no row has another entity's ID; undo gives the table hash back |
| RT-2 | suggest says `in_place_correction=true` for a key column; undo `batch 1 undone, 0 rows put back, rows skipped: 72` | suggest says `false`; confirm `--in-place` and apply refuse; an undo that restores nothing exits non-zero, batch stays `done` |
| RT-5 | ClickHouse undo with the lock held: exit 0, `batch 1 undone` (PostgreSQL already refused) | both refuse with `another ... is running` |
| RT-1 | `KeyError: 9999` in `target_mapping` | row gets `{NULL}` and `{needs_review}` |
| RT-7 | reported skipped 7 (3 hand-changed, 4 already put back) | 3 |

RT-3 choice: `with_names` keeps the value (writes only the ID) of a key whose name is the raw spelling of a key with another
(ID, status). Excluding rows written in this batch needs state and does not cover a second apply; this is stateless and
idempotent. Such a key is counted in `inplace_skipped_no_unique_english`.

RT-6 NOT fixed: the rule "refuse a PostgreSQL undo while a newer `done` batch exists" makes the locked contract test
`tests/contract/p1_s10/test_p1_s10_pg.py::test_P1_S10_T02_rows_written_by_a_newer_batch_are_untouched_and_counted` fail (it
undoes batch A while B is `done` and expects the skipped count). The `ponytail:` limit comment of `undo_pg` stays true. Options
for the lead: change T02 and the plan wording, or refuse the undo of B once an older batch of the binding is `undone`.
