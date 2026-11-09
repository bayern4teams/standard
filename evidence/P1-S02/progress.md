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
