# P1-S02 progress (PROCESS-1: one agent writes the tests first, then the code)

Graphs: graphify, graft and codebase-memory were not needed for the test phase (new module, no
existing caller); code was found by reading `src/standard/profile/profile.py` (source streaming,
`readonly=1`), `db/ident.py`, `norm.py`, `tests/support/containers.py`, `tests/contract/p0_s16`.

## Test writer (phase A)

Done: contract tests T01-T06 under `tests/contract/p1_s02/` (helpers, split, context_hash, stream,
memory, runner, MUTATE.txt), `P1-S02` in `tests/pending.txt`.

### API the tests fix (the plan names no signatures; A1: reported to the lead)

- `standard.values.split.split_cell(raw: str, value_format: str, delimiter: str | None = None)
  -> list[str] | None`. `None` = `split_status='unclear'`. `atomic` and `native_array` return
  `[raw]` unchanged.
- `standard.values.stream.context_hash(ctx: dict) -> str` (hex digest of the plan's formula).
- `standard.values.stream.stream_binding(work, source, binding_id) -> int`: `work` is a psycopg
  connection to stdwork, `source` is a psycopg connection (PostgreSQL) or a clickhouse_connect
  client (ClickHouse), with no open transaction. Reads `work.source_binding`, writes
  `observed_value`, `raw_variant`, `raw_cell`. The return value is not tested.

### Readings of the plan the tests lock (each is an open question for the lead)

1. Unclear cell (T01/T04, json_array): `raw_cell` row with `split_status='unclear'`, empty
   `part_value_ids`, and NO `observed_value` for the whole cell (flag `split_unclear` is not used by
   this step). Alternative: also an `observed_value` of the whole cell flagged `split_unclear`.
   Recommendation: as tested (the plan says "marked unclear with no parts").
2. `raw_variant` of a multi-value binding holds the PARTS (raw_value = the part: stripped for
   delimited, the string or integer text for json, the element for native_array), not the cell.
3. Blank atomic values (`''`, whitespace) are observed values (norm_value `''`), as the
   `tier0.blank` method needs; NULL rows are not.
4. A cell with zero parts (`[]`, `,,`, empty native array) is not in the fixtures: the plan says
   neither whether a `raw_cell` row exists nor with which status. Left open.
5. `last_seen` moves for values present in the run; the tests do not assert it for absent values.
6. JSON string parts are not stripped by the tests' expectation in T03 (compared by `norm_value`);
   the DB fixtures use JSON parts without padding, so either reading passes.
7. Plan limit, not tested: a btree key over 2,700 bytes fails (`observed_value` UNIQUE, `raw_variant`
   and `raw_cell` PKs), so a very long value stops the run. Fixtures stay short.

### Source server note

`~/std-run/standard-b` had 21 commits of an older history (the laptop branch was rewritten). They
are kept on the branch `pre-p1s02-old-history`; `impl/phases-0-3` there now follows the laptop.

## Implementer (phase B)

Graphs: not used (new package `values/`, no caller); `profile/profile.py` read for the source
streaming pattern (`query_row_block_stream`, `readonly=1`).

Done: `src/standard/values/split.py` (`split_cell`), `src/standard/values/stream.py`
(`context_hash`, `pg_query`, `ch_query`, `stream_binding`, `ingest`), unit tests in
`tests/unit/test_values_stream.py` (query text, `ingest` against stdwork, both sources, read-only
transaction), mutmut selection for T03 and T06 in `pyproject.toml`.

Server runs (standard-b, flock): contract `tests/contract/p1_s02` + `tests/unit`: 433 passed,
1 failed (`tests/unit/test_refdata_live.py::test_last_modified_probe_reads_the_header_the_manifest_recorded`,
a live-network probe of iso639_3: `check(...)` returned an empty list; not from this step). T05:
peak RSS 57,155,584 bytes (limit 500,000,000), 2,000,000 rows, 500,000 distinct values, source
write counters unchanged (evidence/P1-S02/t05_stream_rss.json).

Choices of the code that the plan leaves open (each is small and local; the tests do not depend
on them):

- `stream_binding` returns the number of distinct `(norm_value, context)` pairs of the run.
- Two more temp tables beside `run_values`: `run_variants` and `run_cells` (the plan names only
  `run_values`; raw_variant and raw_cell need their own run counts). No primary keys on them: a
  batch is added up in Python, later batches in the final `GROUP BY`.
- ClickHouse arrays use the `ARRAY JOIN` clause, not the `arrayJoin` function (same rows; the
  context expressions can refer to `s`).
- `ANALYZE` of the temp tables before the merge (temp tables are not auto-analyzed).
- A run is one transaction on the work connection: a failing run changes nothing (P1-Q4 is about
  `std run`, not this step).
- `last_seen` is set only for values present in the run.
- Zero-part cells (`[]`, `;;`) write a `raw_cell` row with `split_status='ok'` and an empty
  `part_value_ids` (open reading 4 above).

Not verified: the mutation gate (`verify.sh --step` was not run, by instruction). The DB-reading
generators `_pg_rows` and `_ch_rows` are reached by two unit tests with real sources; the
rest of `stream.py` by the text and `ingest` unit tests.

Guard `check_contract_untouched` (laptop, `--cloud`) fails on two commits, neither fixable without
rewriting history shared with P1-S05:
1. `ddaf262` (IMPL) changed `tests/contract/p1_s02/p1_s02_helpers.py` and `test_p1_s02_memory.py`:
   T05 used the case's context (a `country` column) for a table with no such column. Fix:
   `make_binding(..., context=None)` and T05 passes `{}`. No assertion changed. It should have been
   a TEST commit.
2. `c660baa` (TEST P1-S05) rewrote `tests/pending.txt` to `P1-S05`, which dropped the line
   `P1-S02` that commit `85b6ca7` had added. P1-S02 is therefore not pending in the final state
   (nothing to remove in the last commit).

## Long values: hash-based unique keys (defect fix, 2026-11-11)

Defect (reading 7 above): a `norm_value`, raw value or raw cell over the btree row limit (2,704
bytes) failed the unique keys of stdwork 0004, so one long cell stopped a whole run. Owner-approved
fix: the keys hold a hash of the long column.

Graphs: codebase-memory (session hook) for the tables; the writers and readers were found with a
text search over `src`, `tests/support` and `scripts` (E3: table names in SQL strings are literals).
Only writer of `observed_value`, `raw_variant`, `raw_cell`: `src/standard/values/stream.py::_merge`.
Only reader of `candidate_rejection`: `src/standard/match/tier0.py` (`REJECTIONS_SQL`, unchanged).

### Test writer

`tests/contract/p1_s02/test_p1_s02_long_values.py` (3 tests: atomic, delimited, json_array; a
PostgreSQL source). Each streams three rows twice: a 10 KB value twice and a second 10 KB value
that differs only in its last character. Checks, all from the test's own rows: no false merge (two
`observed_value` rows, two long `raw_variant` rows, two `raw_cell` rows), the repeat merges
(occurrences 2 and 1; the same after the second run, which goes through `ON CONFLICT`), each
`raw_variant` points at its `observed_value`, `part_value_ids` in cell order. The values are random
letters and digits so the index row cannot be compressed under the limit. Failure proof:
`TESTS_FAIL.md`, section "Long values".

Small choices: PostgreSQL source only (the keys are in stdwork; the source kind does not reach
them; other option: also ClickHouse, three more tests for no new path). `native_array` not
tested (its cell is never stored; the parts take the same path as the atomic value).

### Implementer

`src/standard/migrations/stdwork/0006_hash_keys_long_values.sql` and the `ON CONFLICT` targets of
`src/standard/values/stream.py::_merge`; unit test
`tests/unit/test_migrate.py::test_stdwork_0006_keeps_the_rows_and_its_keys_take_long_values`
(0001-0005 applied, rows written, 0006 applied: the rows are equal, equal keys are still refused,
two 10 KB values differing in the last character are accepted in all four tables).

Checked in 0004 and 0005 (every unique key or index over a text column):

| Table | Key or index | Result |
|---|---|---|
| `observed_value` | `UNIQUE (binding_id, norm_value, context_hash)` | replaced by unique index `observed_value_key` over `work.text_sha256(norm_value)` |
| `raw_variant` | `PRIMARY KEY (binding_id, raw_value, context_hash)` | replaced by unique index `raw_variant_key` over `work.text_sha256(raw_value)` |
| `raw_cell` | `PRIMARY KEY (binding_id, raw_cell, context_hash)` | replaced by unique index `raw_cell_key` over `work.text_sha256(raw_cell)` |
| `candidate_rejection` | index `candidate_rejection_lookup (entity_type, norm_value)` | replaced by a hash index on `norm_value` (same name) |
| `source_binding` | `UNIQUE (db_id, schema_name, table_name, column_name)` | kept: identifiers (PostgreSQL 63 bytes each; ClickHouse names are file names, 255 bytes each), under the limit together |
| `match_policy_version` | `PRIMARY KEY (entity_type, version)` | kept: `entity_type` is one of the fixed type codes |
| `value_mapping`, `column_action`, `run` | keys over `bigint` only | kept |
| 0005 | one `INSERT` into `work.action_type` | no key or index |

`context_hash` is a 64-character digest in every key. 0001-0003 were not in the task and were not
checked.

Choices (each with the other options):

1. Hash: SHA-256 through `work.text_sha256(text)`, an SQL function declared `IMMUTABLE` over
   `sha256(convert_to(v, 'UTF8'))`. `convert_to` is `STABLE` in PostgreSQL 16 (checked in
   `pg_proc` on the test server: `convert_to|s`, `sha256(bytea)|i`, `md5(text)|i`), so an index
   cannot use it directly; the wrapper is the standard way and is correct while nobody replaces
   the default conversion to UTF8. Other options: `md5(text)` (built in and immutable, no function,
   but collisions can be built, and a collision is a false merge); `hashtextextended` (64 bit, not
   stable across major versions); pgcrypto `digest` (a new extension).
2. Expression unique indexes, not a stored generated hash column. Other option: a column
   `GENERATED ALWAYS AS (work.text_sha256(...)) STORED` and a key over it, which keeps the primary
   keys but adds a column to three tables and rewrites them. Consequence of the choice:
   `raw_variant` and `raw_cell` have no primary key any more (a unique index over NOT NULL columns
   instead); logical replication of these tables would need `REPLICA IDENTITY`.
3. `candidate_rejection_lookup` is now a hash index on `norm_value` alone (no size limit, the query
   of `tier0.py` needs no change). Other option: a btree over `(entity_type,
   work.text_sha256(norm_value))`, which needs the hash in every reader's `WHERE`.
4. `_merge`: only the per-cell lookup of `raw_cell` (`part_value_ids`) names the hash, so it stays
   an index lookup; the set joins of the merge are left as they were (the planner hash-joins them;
   no index is needed). A later reader that looks up one `norm_value` or `raw_value` must add
   `work.text_sha256(col) = work.text_sha256(%s)` beside the equality to use the index.

### STATE at the stop for the usage limit (2026-11-11), long-values fix: NOT finished

Done:
- Test written and committed (WIP TEST 0ffcf71), synced to the server clone `~/std-run/standard`.
  `P1-S02` is in `tests/pending.txt` (delete the line in the final IMPL commit).
- Code written, in this WIP IMPL commit, NOT yet run anywhere: migration 0006, `stream.py`
  `ON CONFLICT` targets, the unit test in `tests/unit/test_migrate.py`. Laptop: `ruff check src`,
  `mypy --strict src/` and `run_all.sh --cloud` passed with these changes in the tree.
  The sections "Test writer" and "Implementer" above describe the intended final state; nothing in
  them is verified by a run yet except the `pg_proc` volatility check.

In progress on the server (queued behind `flock /tmp/std-heavy.lock`, started before the stop; it
may finish on its own):
- L3 failure run of the new test on 0ffcf71 (no fix): log `~/std-run/a-p1s02-long-fail.log`, exit
  file `~/std-run/a-p1s02-long-fail.exit`. Expected: 3 failed with the index row size error
  (`ProgramLimitExceeded`, index `observed_value_binding_id_norm_value_context_hash_key` or the
  `raw_cell`/`raw_variant` primary keys).

Next, in order:
1. Read the last 30 lines and the `E ` lines of `a-p1s02-long-fail.log`; if the failure is the
   index row size error, append a section "Long values" to `TESTS_FAIL.md` (command, result line,
   one row per test) and commit `TEST P1-S02: long values (hash-based keys)` (tests and evidence
   only). If it fails for another reason, fix the test first.
2. Bundle and sync (this WIP IMPL commit is not on the server yet), then run on the server
   `tests/contract/p1_s02 tests/contract/p1_s01 tests/contract/p1_s03 tests/contract/p1_s05 tests/unit`
   (log `~/std-run/a-p1s02-final.log`). The new migration changes the `refdb_loaded` cache key:
   the volume is rebuilt (about 35 min) and `std refdata seed` runs again (3600 s timeout in
   `tests/support/cli.py`; if hit, stop and report). Check `df -h /home` first (59 GB free at the
   last check; stop below 40 GB).
3. Green except the gpu-marked P1-S03 T06: delete `P1-S02` from `tests/pending.txt`, run the
   guards, commit `IMPL P1-S02: hash-based unique keys for long values`, replace this STATE
   section by the results and what is not verified.

Open points: none that need the owner. To confirm in the run: `ON CONFLICT` infers the expression
indexes; T05 (2,000,000 rows) keeps its time and memory with the hash indexes.
