# P1-S12 progress

## Implementer

### STATE (2026-11-12, stopped for limit)

Done: `src/standard/writeback/ch.py` (map refresh), `ddl.py` (dropped context key, `map_table_statement`, apply dispatch), `pg.py` (`record_batch` shared), unit tests `tests/unit/test_writeback_ch.py`; commit d8e4ccb is on the server clone A.
Running: on the server, `~/std-run/a-s12-impl-1.log` / `.exit` (`tests/contract/p1_s12 tests/unit`, started once; do not start a second copy while `.exit` is missing). Result: 12 failed (one cause, see choice 9). Fix made; next run is a-s12-impl-2.
Next: `std-server run 'cat ~/std-run/a-s12-impl-1.exit; tail -n 30 ~/std-run/a-s12-impl-1.log'`; fix failures (likely areas: app user cannot see `system.dictionaries` or run `EXCHANGE TABLES`: add the grant to `ddl.ch_statements`, list it in the choices; Arrow insert into `LowCardinality`). Then run `tests/contract/p1_s08 tests/contract/p1_s09` (regression), guards, final `IMPL P1-S12:` commit that removes only the `P1-S12` line of `tests/pending.txt`, report to `.handoff/P1-S12.impl.md`.

Graphs (E1): not used (codebase-memory gave only names; code read directly).

### Implementer choices

1. `ddl.ch_context` leaves out a key that needs the join and has no `ch_context_dicts` entry (lead decision 1); the map and the ALIAS tuple are keyed without it. The old unit test `test_ch_join_without_chained_dictionary_is_refused` asserted the refusal; replaced by a test of the new behaviour (the lead's decision overrules it).
2. Rows that fall together once a key is dropped keep their result when all agree and become `ambiguous` when they differ (atomic `{entity_id: NULL, status: ambiguous}`; a cell `{entity_ids: [], statuses: [ambiguous]}`). The plan does not say what a value with the same result in all contexts shows; it keeps that result.
3. The plan's step 4 drops `map_<b>_new` right after the exchange, but then the old map is gone and "exchange back" cannot restore it. Order used: exchange, reload and check, then drop `_new`; on failure exchange back, reload again (best effort), then drop `_new`.
4. Reload of the main dictionary: both a raised `ClickHouseError` and a non-empty `system.dictionaries.last_exception` count as failure (lead decision 2); the text of both is in the error, exit 1.
5. Old content for the history keys is read from `std.map_<b>` (plan step 2), not from earlier history rows; native `Array(String)` uses the atomic target mapping (element spellings), `json_array`/`delimited` the cell mapping.
6. `write_batch.chunks_total` is NULL for ClickHouse (no chunks); a `running` batch left by a crash is marked `failed` at the next apply.
7. Statement text is built in small functions of `ch.py` (the SQL guard does not follow helper results; identifiers go through `ch_ident`); the read of the map uses the `{t:Identifier}` parameter.
9. Server run 1: all 12 failed with `ACCESS_DENIED ... SELECT ON system.dictionaries` for the app user: added `GRANT SELECT ON system.dictionaries TO <app>` to the mode D script in `ddl.ch_statements` (a missing grant goes into the DBA script, lead decision). Run 2 (a-s12-impl-2: 11 failed, 1 passed): system.dictionaries shows no row to the app user without `SHOW DICTIONARIES`: added `GRANT SHOW DICTIONARIES ON std.* TO <app>` too. Both listed for the owner as script changes of P1-S08.
8. `pyarrow` added to the mypy `ignore_missing_imports` list in `pyproject.toml` (no stubs); the dependency was already declared.

---

## Test writer

### STATE (tests finished, 2026-11-12; nothing is running on the server)

Done: `tests/contract/p1_s12/` (`conftest.py`, `p1_s12_world.py`, `test_p1_s12_apply.py` T01 x5, T02, T03; `test_p1_s12_context.py` T04 x3; `test_p1_s12_arrays.py` T05 x2; `MUTATE.txt`), line `P1-S12` in `tests/pending.txt`, `TESTS_FAIL.md`. Ruff clean. Server clone A at `07489c9`, log `a-s12-test-3`: `12 failed in 55.75s`, all for the missing behaviour. Probe logs `a-s12-probe-1`, `a-s12-probe-2`: the test bodies pass against a hand-written apply done in SQL by the admin. Left on the server: `~/std-run/probe-s12/` (probe file), the logs.
Next: nothing for the writer. Guards: see the lead's report.

Graphs (E1): not used (graphify and graft have no build here, codebase-memory gave only names): the plan sections, the P1-S08 and P1-S09 test helpers, `writeback/ddl.py` and the P1-S03 ClickHouse context test were read directly.

### Choices (the plan leaves them open; each taken with the simplest reading; the lead may overrule)

1. **Mode D only.** Every test uses `ch_case` of P1-S08 (write mode D): the DBA (the test) runs the plan's script as the server admin, with both placeholders replaced by one password, then `std writeback apply` runs as the restricted app user (`SELECT, INSERT, CREATE TABLE, DROP TABLE ON std.*` and `SYSTEM RELOAD DICTIONARY ON *.*` only, as the generated script grants). Mode W (apply runs the DDL and needs `SRC_<NAME>_DICT_PASSWORD`) has no test: the plan's table has none.
2. **stdwork is planted by SQL** (as the P1-S09 tests do; the matcher is not under test): observed values, raw variants (atomic and native arrays), raw cells (JSON arrays), current mappings and an older closed mapping for every fifth value. The oracle is `oracle()` of P1-S09 (the plan's "same as P1-S09 T01") or the test's own calculation from the planted states. Pieces are imported from `tests/contract/p1_s09/p1_s09_world.py` (`canon`, `hash_json`, `norm`, `new_event`, `mapping_rows`, `oracle`, `work_rows`, `make_raws`, `STATE_CYCLE`, `STATUS_OF_STATE`, `entity_default`): if that file is renamed, this step breaks.
3. **T01** uses a same-table context (`{"columns": {"country": "s.`country`"}}`, `country` is `Nullable(String)` with NULLs): the map has a `country String` column, `''` for NULL (the plan's DDL comment). 3,000 rows, about 200 values, all statuses. It also checks the map row count and `system.dictionaries` (`LOADED`, `element_count` = planted keys, `last_exception = ''`; step 5).
4. **Extras of T01** (the plan's steps, not separate table rows): (a) dictionary dropped by the DBA -> apply exits non-zero, names `dict_<b>` and `std writeback plan`, writes no map (step 1); (b) a second apply after a later decision replaces the map, `std` holds only `map_<b>` and `dict_<b>` (steps 3-4); (c) a map of 100,120 keys is complete (step 3's 100,000-row inserts; only the result is observable); (d) `write_history_key` rows: none for old content on the first apply, old and new content on the second (step 2; the shape `{entity_id, status}` from P1-S09's column comment, non-resolved: `entity_id` NULL or 0 accepted).
5. **T02** reads `system.parts` (names, rows, `bytes_on_disk` of active parts) before and after apply, `system.mutations` (0 rows) and the source values; it first checks that ALIAS values became visible.
6. **T03**: the DBA runs `REVOKE SELECT ON std.map_<b> FROM std_dict` after a first good apply (a partial revoke of the `std.*` grant: works on 26.8.2.7, probe). A second decision is planted. Apply must exit non-zero, `system.dictionaries.last_exception` is non-empty, the first ClickHouse error name in it (`ACCESS_DENIED`) must appear in the apply output ("error with the exception text"), the ALIAS values still equal the first oracle, `std.map_<b>` has its old content back, and `work.write_batch` shows `done, failed`. After `GRANT SELECT` back, the next apply works (`done, failed, done`). The exit code is only "non-zero".
7. **T04**: three tests. (a) chained context (`ch_context_dicts`, `company.country`): "Paris" in companies of country FR and US gets two different resolved IDs. (b) apply reloads the chained dictionary: a company is added after the first apply, its rows are NULL while the dictionary is stale (premise, asserted) and map after the next apply (step 6). (c) duplicate context key (set at `set-context` by P1-S03: `ch_context_dicts` is not stored; the test checks that): every "Paris" row (a value with two different mappings by context) shows `(NULL, 'ambiguous')`. Only Paris is asserted: the plan does not say what a value with the same result in all contexts shows.
8. **T05**: native `Array(String)` (spellings with case and padding, an empty array, a repeated element) and JSON-array `String` (valid cells, repeated parts, four unclear cells). Arrays hold `0` for an element without an ID and the status of each element; an unclear JSON cell gives `[]` and `['needs_review']` (the same target mapping as P1-S09 T05).
9. **Names**: the source database is `new_name()` (short, alphanumeric): no random Unicode name, so the P1-S08 T05 path-length trap cannot occur. Hostile text is only in the raw values (quotes, tab, backslash, Unicode).
10. **MUTATE.txt** lists no module and no test (the table marks no test M, and a module without an M test fails the gate), as P1-S08 and P1-S09.

### Open questions for the lead (the plan is wrong or silent; not chosen by the writer)

1. **Dropped ALIAS context and `plan`.** After `set-context` drops `ch_context_dicts` the stored context keeps `columns` and `join`. `std writeback plan` (P1-S08 `ddl.ch_context`) then refuses it: "context key 'country' needs the join, and a ClickHouse ALIAS column cannot join". The T04 duplicate-key test needs a plan that works. The plan sentence ("the context for ALIAS is dropped, and context-dependent values show `ambiguous`") implies: the key is left out of the map and of the ALIAS tuple, and apply writes the map keyed by `raw_value` only, with `ambiguous` for a value whose mappings differ by context. That change is in `ddl.py` (P1-S08 code), so it belongs to the P1-S12 implementer. The test expects exactly this and nothing more.
2. **`SYSTEM RELOAD DICTIONARY` on 26.8.2.7 raises** (`Code: 497 ... ACCESS_DENIED`) when the source cannot be read; the plan says it "returns OK even on failure". The probe also showed `system.dictionaries` then reads `status = LOADED` with the old data, the old `element_count` and a non-empty `last_exception`. Apply must handle both (a raise or a quiet failure), restore the map and print the exception.
3. **Does the app user see `system.dictionaries`?** The probe ran as admin. The generated grants (`SELECT, INSERT, CREATE TABLE, DROP TABLE ON std.*`, `SYSTEM RELOAD DICTIONARY ON *.*`) may not let the app user read `system.dictionaries` (rows are filtered by `SHOW DICTIONARIES`) or run `EXCHANGE TABLES` on 26.8.2.7. Not checked. The tests run the generated script as it is; if the script needs one more grant, that is a change of P1-S08's script that the lead decides.
4. **Dependency:** P1-S12 lists S06 and S08, but T03 and one extra read `work.write_batch` and `work.write_history_key` (migration of P1-S09). They exist on the branch since `8ec1a07` (P1-S09 WIP); keep P1-S09 before P1-S12.
5. Mutation: recommend marking T01 and T04 M and listing the new map-writer module (MUTATE.txt is locked, so the lead decides).

### What the implementer must know

- CLI: `std writeback apply --binding ID` already exists for ClickHouse (P1-S08: checks the ALIAS columns, exits 0 with "columns ... exist"). The tests need the whole of steps 1-7 there; they never call `plan` after the script except in the fixture.
- The test runs apply as the restricted app user (no `SRC_TESTCH_DICT_PASSWORD` in the `.env`, mode D). Step 5 must read `system.dictionaries` as that user.
- Map columns the tests rely on by name only through the plan: `raw_value`, one `String` column per context key, `entity_id`, `status`, `entity_ids`, `statuses` in `std.map_<b>`; `std.map_<b>_new` is created with the same `CREATE TABLE`; after a good apply `std` holds only `map_<b>` and `dict_<b>` (plus `ctx_<b>_<name>` for chained contexts). T03 compares the full content of `std.map_<b>` (the key columns, `entity_id`, `status`) before and after the failed apply.
- Non-resolved values: `entity_id 0` and the status text; multi-value: `0` for a part without ID, arrays of equal length; unclear cell: `entity_ids = []`, `statuses = ['needs_review']`.
- `NULL` in a context key is `''` in the map (the ALIAS uses `ifNull(toString(..), '')`).
- A failed apply: exit non-zero, output with the ClickHouse exception text, previous map restored by `EXCHANGE`, `write_batch.status = 'failed'`; no half-written map stays in `std.map_<b>`.
- The batch of a good apply has `kind = 'id_status'`, `status = 'done'`; `write_history_key` has a row per mapping key `(raw_value, context)` of the new map with `old_entity` from `std.map_<b>` (NULL when the map was empty) and `new_entity`.
- The context dictionaries must be reloaded by apply (the test makes one stale on purpose).
- The test's `apply` runs per test with 2,000-3,000 rows and once with a map of 100,120 keys; insert in blocks of 100,000.
