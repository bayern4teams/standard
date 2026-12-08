# P1-S02 survivors — final verdicts (deep gate rerun of 2026-12-08, survivor mini-cycle)

Deep-profile rerun after the survivor kill tests `tests/unit/test_values_stream_survivors.py`
(commit 899ac82). stream.py kill_rate **0.8310** (520 killed + 11 timeout, 108 survived,
0 no-tests) >= 0.75 => PASS; split.py 0.9524 (20 killed, 1 survived) => PASS; gate exit 0,
`unreached_tests` empty. Prior run: 0.7355 (164 survivors, FAIL).

Every one of the 108 remaining survivors is **equivalent** — same behavior for every input,
reason per class below. None of them is in a core module (02 §2), so no SURVIVORS.md name
check binds; the names and reasons are recorded for the lead anyway.

## What the kill tests (899ac82) killed

- `context_hash` 18, 19, 20, 21, 22, 23, 25, 26 — every surrogatepass-path mutation either
  raises (TypeError/LookupError/UnicodeEncodeError) or hashes different bytes; pinned by the
  exact surrogate-context digests in
  `test_context_hash_of_a_surrogate_context_is_the_surrogatepass_digest`.
- `_storable` 1, 3, 7 — `test_storable_rules` (NUL at any position, lone surrogate).
- `_context_json` 3, 7, 11, 12 — `test_context_json_stores_the_escape_of_an_unstorable_string`
  (exact texts: the escaped NUL context, `Köln` verbatim for `ensure_ascii=False`).
- `_context_columns` 15, 17 — exact message pin with TWO unknown keys
  (`test_unknown_context_keys_are_all_named_with_the_allowed_list`).
- `_ch_query` 42, 46, 47 — exact query text with a `join`
  (`test_ch_query_carries_the_context_join`).
- `_pg_rows` 11, 12 — the cursor NAME read from `pg_cursors` mid-stream
  (`test_pg_rows_streams_from_a_named_read_only_cursor`).
- `_ch_rows` 5, 7, 11 — the `readonly=1` setting read back from `system.query_log`
  (`test_ch_rows_runs_with_readonly_one`).
- `_load` 24, 28, 30, 43, 45, 46, 49, 51, 55, 56, 57, 58, 88, 93, 94, 95, 96, 97, 98, 99,
  100, 101, 102, 103, 104, 105, 106, 107, 108, 109 — the 0019 marker tests
  (`test_atomic_run_marks_unstorable_values_and_writes_no_cells`,
  `test_atomic_surrogate_and_second_run_of_a_failed_value`,
  `test_mixed_json_array_batch_marks_every_cell_kind`, `test_delimited_run_failure_rules`):
  wrong statuses hit the 0019 CHECKs, wrong NULLs hit the NOT NULLs of 0004, and the escaped
  spellings, `save_status`/`split_status` columns and `part_value_ids` are asserted exactly.

All tests passed against the current `src/` before the rerun (GREEN; no src defect found —
log `~/std-logs/q1-p1s02-survivors-green.log`, 30 passed with the existing stream units).

## Remaining survivors — equivalent, per class

- `_merge` 6, 7, 10, 11, 14, 15, 22, 23, 25, 27, 30, 31, 33, 34, 36, 37, 39, 40, 46, 47, 49,
  52, 53, 55, 56, 62, 63, 65, 67, 70, 73, 74, 76, 77, 79, 80, 82, 83, 85, 86, 92, 93, 95, 98,
  99, 101, 102, 108, 109, 111, 113, 116, 117, 119, 122, 123, 125, 126, 128, 129, 131, 132,
  134, 135, 137, 138, 144, 145, 147, 150, 151, 153, 154 (73): every one is a SQL keyword or
  identifier CASE mutation (`ANALYZE`/`analyze`, `INSERT INTO`/`insert into`,
  `EXCLUDED.OCCURRENCES`, `PG_TEMP.RUN_VALUES` …). Unquoted SQL identifiers and keywords are
  case-insensitive in PostgreSQL, so each mutant submits the same parse tree; a case change
  of an unquoted name cannot select a different table, column or function.
- `_load` 127, 128, 130, 131, 135, 136, 138, 142, 143, 145 and `ingest` 22, 23: the same
  SQL-case argument for the COPY headers, `FROM STDIN` and the `DROP TABLE` list.
- `ingest` 4, 7: `batched(rows, BATCH, strict=None)` / dropped `strict` —
  `itertools.batched` defaults to `strict=False`, and `None` is falsy there as well; the
  generator length is fixed by `batched`, not by the callers.
- `_load` 66, 69, 70, `_pg_rows` 19, 22, 23, `_ch_rows` 18, 19: `zip(a, b, strict=True)` with
  the `strict` argument weakened — `keys` and the SELECT columns come from the same
  `_context_columns(b)` dict (and `norms` is built by comprehension over `parts`), so the
  two iterables have equal length by construction and `strict` can never fire.
- `_load` 33: the condition `(b.value_format in MULTI) or True` only routes NON-multi formats
  through `split_cell`, which returns `[raw]` for `atomic`/`native_array`; the branch below
  re-tests the unmutated `b.value_format in MULTI`, so the `parts` value is never read in
  those cases. Dead computation, identical rows.
- `_load` 90: `_storable(raw) and _storable(norm)` → `or`: `norm_value` is
  NFKC+casefold+whitespace-collapse and never introduces or removes a NUL byte or a lone
  surrogate, so `raw` is storable iff `norm_value(raw)` is storable; `and` and `or` coincide.
- `_pg_rows` 6, 8, 10: `SET TRANSACTION READ ONLY` case (same statement);
  `row_factory=tuple_row` → `None`/absent — psycopg's default row factory IS `tuple_row`.
- `_binding` 1, 8, 9, 11: default row factory (as above) and SQL-case mutations
  (`select`, `SCHEMA_NAME`, `from`/`where` — same parse tree).
- `context_hash` 5, 17, 24: `ensure_ascii=None` (falsy — `json.dumps` picks the same
  non-ASCII-preserving encoder as for `False`, checked byte-for-byte);
  `encode("UTF-8")` vs `encode("utf-8")` (codec lookup is case-insensitive), alone (17) and
  combined with `surrogatepass` (24).
- `_context_json` 9: `ensure_ascii=None`, as for `context_hash` 5.
- `_storable` 6: `encode("UTF-8")` codec case, as above.
- `_escaped` 4: `json.dumps(text, )` — dropping the explicit `ensure_ascii=True` leaves
  `json.dumps`' own default, which IS `True`; byte-identical for every input.
- split.py `x_split_cell__mutmut_10`: unchanged from the previous run (module PASSes at
  0.9524; the one survivor was already recorded then).

## Notes for the lead

- No test failed against the current `src/` during this cycle — no behavioral finding.
- The gate's disk guard (refdb_loaded needs 3x the release folder free at docker root)
  blocked the first attempt on 2026-12-08 at 7.3 GB of 8.0 GB required; freed by removing
  stale regenerable scratch (old geonames extraction temp of 2026-12-03, old pytest tmp
  trees, the scratch mutant index) to 8.4 GB. No docker volume was touched (the warm
  `std-test-refdb-357229ba` volume matched the current migration key throughout).
- Gate log: `~/std-logs/q5-gate-P1-S02-rerun.log` (exit 0); GREEN test log:
  `~/std-logs/q1-p1s02-survivors-green.log`.
