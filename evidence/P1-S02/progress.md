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

### STATE at the stop for the usage limit (2026-11-12), long-values fix: NOT finished

Done: L3 failure proof recorded in `TESTS_FAIL.md`, committed as `TEST P1-S02: long values (hash-based
keys)` (8cf5094). Code (cab8f60: migration 0006, `stream.py` ON CONFLICT targets, unit test) is
still NOT run anywhere and NOT on the server (server clone is at 0ffcf71). No server run is going;
the P1-S05 swap check is finished and its temporary edit is removed from the server clone.

Result (lead, 2026-11-12), code at cab8f60 on the test server:

- Run `~/std-run/a-p1s02-0006-1.log`: `1 failed, 512 passed, 8 errors`. The failure is the gpu-marked
  P1-S03 T06 (no model endpoint, owner part). The 8 errors were the known seed timeout in the P1-S05
  world fixture on a freshly built volume.
- Re-run `~/std-run/a-p1s02-0006-2.log` (`tests/contract/p1_s05 tests/contract/p1_s02`):
  `69 passed in 3594.29s`, exit 0.
- `P1-S02` removed from `tests/pending.txt`; guards pass (8 of 8).

STATE: P1-S02 built. Nothing owed.

## Test writer (round 2 — owner per-value failure decision, 2026-12-03, decision-log #284 row)

Graphs (E1): not used — test-only round on the existing harness; `values/stream.py`,
`values/split.py` and stdwork 0004/0006/0018 read directly.

Done: `tests/contract/p1_s02/test_p1_s02_bad_value_failure.py` — 9 tests over three RT
fixtures (RT-1 PG json_array with a NUL-escape and a lone-surrogate cell next to good cells and
one unclear cell; RT-2 CH atomic String with a real NUL byte after a clean run; RT-2 second
fixture with the NUL in the context column). Each asserts: the run returns, the good rows load
with the fixture's own counts, the bad cell/variant/pair is present and marked failed, nothing
is half-written (the 0018 referential rules re-queried after the partial failure), and a second
clean run changes nothing and marks nothing new. L3 proved locally (`9 failed in 16.80s`,
`~/std-logs/q1-p1s02-rt-red-1.log`), rows in TESTS_FAIL.md; `P1-S02` re-added to
`tests/pending.txt` (the 0018-round-2 precedent of P1-S01, commit a1287bc). `verify.sh --step`
not run: the step's 67 finished tests would XPASS-fail under the reopened pending line (same
deviation as that precedent); ruff check + format pass on the file.

OPEN ITEM FOR THE OWNER — the failure-marker mechanism (the decision names none; tests read
the recommended one, stdwork 0019):
- `work.raw_cell.split_status` CHECK widened to ('ok','unclear','failed') — whole-cell failures
  (the RT-1 JSON cells; the source cell text is plain ASCII, so it is the raw_cell key verbatim).
- `work.raw_variant.save_status text NOT NULL DEFAULT 'ok' CHECK (save_status IN ('ok','failed'))`
  — value- and context-level failures (the RT-2 NUL value and NUL context).
Other options: a `flags` value on observed_value, or a separate `work.failed_value` table; any of
them means editing the two marker queries in this file — everything else asserted is mechanism
-neutral.

Choices/limits the tests lock (each an open question if the owner reads it differently):
1. Text PostgreSQL cannot store cannot key a marker row: a failed raw_variant is matched by its
   context_hash and by substrings ("Ru", "st"; "ok") — any escaping/percent-encoding passes.
2. `raw_variant.value_id` is NOT NULL with the 0018 composite FK: a value-level failed row must
   point somewhere — 0019 either makes value_id nullable or the implementation adds a placeholder
   observed_value. The tests accept both (they only pin the ok rows, save_status='ok', and the
   failed markers). RT-1 is the exception: cell-level failure needs no value pointer (raw_cell
   has no FK), so there observed_value is asserted EXACTLY equal to the good rows — an unstorable
   cell must not leave a decision unit behind.
3. Mixed cells with both a good and a bad part are NOT tested (the decision does not say whether
   the good part loads); fixtures use one-part bad cells, per the owner reproducers.
4. The pipeline `run` row not flipping to 'failed' is P1-S03 `match/pipeline.py` behaviour, not
   asserted here (this file tests `stream_binding` itself).

Next: implementer adds stdwork 0019 + per-value failure handling in `stream.py` (skip/mark the
failing value in `_load`/`_merge`, keep the run transactional), then clears the pending line on
the green run.

## Implementer (round 2 — per-value failure of unstorable cells/values, 2026-12-03, #284)

Graphs (E1): not used — the work is one migration file plus the known writer `values/stream.py`
(its writers/readers were catalogued in the long-values section above).

Done:

- `src/standard/migrations/stdwork/0019_value_failure_markers.sql`: the OPEN ITEM's recommended
  mechanism exactly — `work.raw_cell.split_status` CHECK dropped and re-added as
  ('ok','unclear','failed') (the 0004 auto-name kept; a 'failed' cell has no parts, so the 0018
  parts-exist trigger keeps holding), and `work.raw_variant.save_status text NOT NULL DEFAULT
  'ok' CHECK (save_status IN ('ok','failed'))`. Like 0018 it needs no re-run guard: the runner
  applies each file once, checksummed.
- `src/standard/values/stream.py`: `_storable` (no NUL byte, UTF-8-encodable), `_escaped` (the
  JSON spelling as the storable stand-in), `_context_failed`/`_context_json`, a
  `surrogatepass` fallback in `context_hash` (a lone surrogate in a context still gives one
  stable hash per context), per-row classification in `_load` with a `save_status` column on the
  `run_values`/`run_variants` temp tables, and the `save_status` in `_merge`'s raw_variant
  insert (ON CONFLICT also refreshes it). The source readers `_pg_rows`/`_ch_rows` are
  unchanged: the rule is enforced before any write, on both sources.
- Mechanism choice for a failed row's `value_id` (tests accept either): a PLACEHOLDER
  `observed_value` whose norm/display/context columns hold the escaped text; `value_id` stays
  NOT NULL with the 0018 composite FK unchanged. Decisive reason: the tests' own
  VARIANTS_OUTSIDE_OWN_VALUES LEFT JOIN counts a NULL `value_id` as "points outside the
  binding's own values", so only the placeholder can pass that guard. RT-1 is the promised
  exception: a failed cell produces no value and no variant (observed_value asserted EXACT).
  A failed pair's `context_hash` is of the ORIGINAL context (queryable, as the tests read it).
  ponytail limit noted in code: an ok spelling equal to another value's escape is a false
  merge, like any key collision over a reversible encoding.
- RT-1 rule kept: one unstorable part fails the WHOLE cell (`split_status='failed'`, parts
  empty, nothing of it stored). Mixed good+bad parts stays the open owner question (choice 3
  above); `_load` carries the one-line comment.
- ClickHouse: same rule (RT-2's NUL value and NUL context are value-level failures); a CH cell
  text that itself holds a NUL uses the escape as its `raw_cell` key (RT-1's ASCII keys stay
  verbatim, as its tests assert).

Runs (laptop, containers): `tests/contract/p1_s02 tests/unit` with the pending line still set —
`59 failed, 562 passed` where all 59 are `XPASS(strict)`, i.e. every P1-S02 test passes
(~/std-logs/q1-p1s02-impl.log). Pending line removed, re-run: `4 failed, 621 passed`
(~/std-logs/q1-p1s02-impl-green.log) — the 4 are `tests/unit/test_loader_skos.py`, committed
mid-run by `806c14d TEST P0-S07` (a registered-loader test for the not-yet-implemented P0-S07
SKOS loader; its failure text names that loader, nothing of this step). ruff check + format and
`mypy --strict src/` pass. Guards `run_all.sh --cloud <merge-base>`: 7 of 8 pass; the one
failure is `check_contract_untouched` on `73c7df4 LEAD` (its own commit edits docs/decision-log.md
and docs/reference-data-setup.md — not this step's, not fixable without rewriting shared
history); the guard is OK on this step's range (`806c14d..HEAD`) and this commit touches only
`src/standard/`, `tests/pending.txt` and this file.

Not verified: the mutation gate (`verify.sh --step` not run, by instruction).

## Q5 mutation gate deep rerun (2026-12-08, lead-directed)

Graphs (#164): not used (gate rerun only). Warm refdb volume (key 357229ba matches the
current migration bytes including 0019; no re-seed). Deep profile applied temporarily in
pyproject [tool.mutmut] per RT-ALL-02, reverted, not committed. Log:
~/std-logs/q5-gate-P1-S02.log, gate exit 1.

- src/standard/values/stream.py: kill_rate 0.7355 (467 killed + 3 timeout, 164 survived,
  5 no tests), threshold 0.75 => FAIL. Recorded per Q5 instruction: no code or test change.
  M module moved since the last (never-run-here) green: 210cb68 (0019 markers + per-value
  failure). Survivors named in evidence/P1-S02/SURVIVORS.md with draft reasons; the
  survivor mass is on the _merge/_load/_pg_rows/_ch_rows failure-marker paths the M tests
  (T03/T06) do not reach.
- src/standard/values/split.py: kill_rate 0.9524 (20 killed, 1 survived), threshold 0.75
  => PASS.
- unreached_tests: none (T03 and T06 reach stream/split functions in mutmut stats).

Next: lead decides per survivor CLASS (selection-first vs in-process rule tests) per
03 §6; rerun this gate after that.

## Survivor mini-cycle: kill tests + deep gate rerun to PASS (2026-12-08)

Graphs (E1): not used — one known module, its mutants and rows were catalogued above; the
surviving-mutant texts were read from a regenerable `mutmut` index (`mutmut show`).

Done: `tests/unit/test_values_stream_survivors.py` (13 tests, commit 899ac82,
`TEST P1-S02: kill tests for the 0019 failure-marker and row-writing survivor classes`).
The method: the previous run's 164 surviving mutants were dumped from a scratch
`mutmut run` index and adjudicated as a class split — 56 behavioral (all in `_load`'s
marker/row-writing logic, `context_hash`'s surrogatepass paths, `_storable`,
`_context_json`, `_ch_query`, `_context_columns`, the `std_stream` cursor name, the CH
`readonly=1` setting) and 108 equivalent (SQL keyword/identifier case, psycopg's default
row factory = `tuple_row`, `ensure_ascii=None` falsy, codec-name case, dropped defaults,
`zip(strict=True)` over equal-length iterables). The new tests pin exactly the behavioral
half: 7 fast in-process tests and 6 container tests (markers through `ingest` against
`work_db` — the 0019 CHECKs and 0004 NOT NULLs do half the killing by themselves; the
cursor name read from `pg_cursors` mid-stream; the stream query's `readonly` setting read
back from ClickHouse `system.query_log`). No pyproject selection change: `tests/unit` is
already selected wholesale by `[tool.mutmut]`.

RED-GREEN: all 13 tests pass against the current `src/` (coverage work, no src defect;
`~/std-logs/q1-p1s02-survivors-green.log`, 30 passed together with the existing stream
units). ruff check + format pass.

Gate (deep profile applied temporarily in pyproject, reverted, not committed; first
attempt blocked by the refdb_loaded disk guard at 7.3 of 8.0 GB — freed stale regenerable
scratch to 8.4 GB, no volume touched): stream.py **0.8310 PASS** (520 killed + 11 timeout,
108 survived, 0 no-tests), split.py 0.9524 PASS, `unreached_tests` empty, gate exit 0
(`~/std-logs/q5-gate-P1-S02-rerun.log`). The 108 survivors are exactly the equivalent
classes; per-mutant reasons in SURVIVORS.md (final version). Gate side effects
(`evidence/P0-S05/sql/*.txt` rewritten by stats) reverted, not committed.

STATE: P1-S02 mutation gate green honestly; no gaming (threshold met with equivalent-only
survivors left; the gate does not need SURVIVORS.md for these non-core modules anyway).
