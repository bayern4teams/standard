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
