# Red team P1-S02, round 1

Head attacked: `eb719b1` (code `src/standard/values/{stream,split}.py`, migration `stdwork/0006`).
Probe file: `evidence/P1-S02/redteam/test_rt_p1s02.py`; raw output: `evidence/P1-S02/redteam/raw_probe_output.txt`
(server logs `rt-p1s02-1`, `-2`, `-4`). Probes assert nothing; the verdict is read from the `RT ...` lines.

Re-run by me on the server (clone B): `pytest -q -p no:randomly tests/contract/p1_s02 tests/unit/test_values_stream.py`
gave `67 passed in 71.60s`, exit 0. No skip, no xfail in the step's tests (grep). The earlier
long-values tests (`test_p1_s02_long_values.py`) are included.

## Verdict: FAIL (2 findings, both OWNER, one high)

| # | Attack | Result | Raw excerpt |
|---|---|---|---|
| RT-1 | JSON cell with valid-JSON escapes that PostgreSQL text cannot hold: `["a\u0000b"]`, `["\ud800"]` next to good cells (`json_array`, PG source) | **FAIL, high, OWNER** | `stream=ERR UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800'`; `stream=ERR DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes`; both `observed=0 variants=0 cells=0` |
| RT-2 | ClickHouse String with a NUL byte, in the value and in a context column, after one clean run | **FAIL, medium, OWNER** (atomicity PASS) | `run with NUL value=ERR DataError: PostgreSQL text fields cannot contain NUL`; `state unchanged after failed run (atomic): True`; context: `ERR UntranslatableCharacter: unsupported Unicode escape sequence` |
| RT-3 | `split_cell` hostility: 200,000-deep nesting, 4,400-digit int, `NaN`, `1e999`, `[-0]`, `true`, null member, BOM, trailing junk, bare JSON string; delimiter `""`/`None`, `||`, regex chars, NBSP, zero-width | PASS (note below) | `deep-nesting: None`, `4400-digit-int: None`, `NaN: None`, `-0: ['0']`, `bom: None`, `empty-delim: RAISED ValueError: delimited cell without a delimiter: confirm the binding's delimiter` |
| RT-4 | Blank and shape edges: `''`, `' '`, zero-width cell, NULL vs `''` context (PG); native_array with a NULL element, `{}`, NULL array and a LEFT JOIN context (4b) | PASS (low note) | `observed=[('', {'country': 'DE'}, 2), ('​', ..., 1), ('x', {'country': None}, 1), ('x', {'country': ''}, 1)]`; 4b: `a/two=1, a/one=2, a/null=1, b/one=1`, equal to my hand count |
| RT-5 | Hostile identifiers (`ta"b; DROP TABLE canary; --`, same for the column) and a write function in a context expression (`nextval('sq')`); unknown context key | PASS | `stream=OK observed=2`; `canary table still there: [(True,)]`; `ERR ReadOnlySqlTransaction: cannot execute nextval() in a read-only transaction`; `sequence is_called after: [(False,)]`; `unknown context key bogus. Fix: use only country, ...` |
| RT-6 | Three concurrent `stream_binding` runs of one binding, 12,000 rows, 4,000 distinct x 3 contexts | PASS | `['OK', 'OK', 'OK']`; `observed rows=12000 (want 12000) occurrences=12000 (want 12000)` |
| RT-7 | Identity across runs: empty source (all counts 0), then one row back | PASS | `after empty source: values=[(1,'a',0),(2,'b',0)]`; `value_ids stable across all three: True`; run3 `a=1,b=1`, cell `["B"]=0` |
| RT-8 | Claims by own SQL: 0006 indexes and constraints; `text_sha256` volatility; 10 KB values twice and one differing in the last char; hand duplicate | PASS | `observed_value_key ... (binding_id, work.text_sha256(norm_value), context_hash)`; `text_sha256 = ('i', True, None)`; `observed rows (len, occ)=[(10001, 1), (10001, 2), (10005, 1)]`; `hand duplicate: duplicate refused` |

## Findings

1. **High, OWNER.** One JSON-array cell that contains `\u0000` or a lone surrogate escape (`\ud800`) stops the
   whole run for the binding. It is valid JSON and a list of strings, so `split_cell` returns parts
   (`src/standard/values/split.py::_json_parts`), but `src/standard/values/stream.py::_load` then fails in
   `COPY` (NUL: psycopg `DataError`; surrogate: `UnicodeEncodeError`). The transaction rolls back, so nothing
   is half written, but every later run of that binding fails the same way until the cell leaves the source.
   Plan P1-S02 says only "any other result (invalid JSON, nested lists, objects) marks the cell unclear";
   it does not say what a string PostgreSQL cannot store becomes. Options for the owner: mark such a cell
   `unclear` (consistent with D9), or strip NUL. Reproducer: bind a `json_array` column, rows `["good one"]`,
   `["a\u0000b"]`, run `stream_binding`; see probe `test_rt1_hostile_json_cell`.
2. **Medium, OWNER.** The same class from ClickHouse: a String value with a real NUL byte aborts the run
   (`DataError`), and a NUL in a context column aborts at `::jsonb` (`UntranslatableCharacter`). The atomic
   rollback holds (state before equals state after). The plan names no handling. Reproducer: probe
   `test_rt2_clickhouse_nul_byte`.

## Notes (not findings)

- RT-3: a delimited cell of only zero-width characters between delimiters yields the part `'​'`
  (`str.strip` does not remove it); `",,,"` yields `[]` with `split_status='ok'` and no parts. Both follow the
  plan text ("strip each part, drop empty parts"); `is_blank` (norm.py) would call the zero-width part blank.
  The plan does not decide; low.
- RT-4: `''` and `' '` merge into one observed value with `norm_value=''` (plan: only NULL is filtered).
  The `tier0.blank` method in the schema suggests a later step handles it; not checked here.
- RT-8: `work.text_sha256` has no ACL (default PUBLIC execute). A pure function; low. `raw_variant` and
  `raw_cell` have no primary key after 0006 (declared in the plan's choices, REPLICA IDENTITY note).
- `stream_binding` has no lock of its own; `src/standard/match/pipeline.py` holds the per-binding advisory
  lock, and RT-6 shows three unlocked concurrent runs still end correct.
- The local `pytest` is blocked here by policy; all tests ran on the server.

DEFERRED (local): none. LIMIT: none.

Tally: 6 pass, 2 fail (2 OWNER), 0 limit, 0 deferred.
