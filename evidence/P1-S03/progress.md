# P1-S03 progress (PROCESS-1: one agent writes the tests first, then the code)

Graphs: graphify, graft and codebase-memory were not needed for the test phase (new module, no
existing caller); code was found by reading `bindings/heuristics.py`, `profile/profile.py`,
`values/stream.py`, `vocab.py` (owner-only pattern: `isatty`, exit 3, typed confirmation),
`events.py`, `cli.py`, `tests/support/`, `tests/contract/p0_s12` (pty helper), `p1_s02`, `p1_s05`.

## Test writer (phase A)

### Choices the plan leaves open (each taken with the recommendation; the lead may overrule)

1. **Detection JSON keys** (T01 reads the match rate, T06 the vote). `source_binding.detection` =
   `{"name_heuristic": {type: 0|1}, "match_rates": {type: share}, "sample_size": n,
   "model_vote": "not configured" | {model, prompt_sha256, entity_type, confidence} |
   {model, prompt_sha256, error}, "suggested": type|"none", "profile_run_id": n}`.
   `match_rates` has one key per `ref.entity_type.code`. The model ID is `STD_LLM_MODEL`.
2. **Where the suggestion lives**: `source_binding.entity_type` / `value_format` / `row_key`,
   `status='suggested'`; "none" is stored as `entity_type` NULL (`detection.suggested = "none"`) and
   the command prints "no type found" for it.
3. **Owner-only confirmation texts** (typed exactly as printed after `type exactly: `):
   `confirm binding <id> <type> <format>` (format as passed: `atomic`, `json_array`,
   `native_array`, `delimited:<sep>`); `reject binding <id>`;
   `set context <id> <sha256 of the context file>`. Events: subject_kind `binding`, subject_id the
   binding ID as text.
4. **`--context-sql FILE`** holds the JSON object of the plan's "Binding context" (`columns`,
   `join`, `ch_context_dicts`). Checks of the plan (`;` refused, `LIMIT 0` in a read-only
   transaction, join gives at most one row per source row) run in `set-context` before the prompt,
   and again in `confirm` if the binding has a context. A rejected context stores nothing.
5. **Reference match rate** counts names with `valid_to IS NULL AND trusted` (global names only, as
   no binding exists yet). The sample for `json_array` columns is the elements of the first 1,000
   distinct cells; for `native_array` the elements.
6. **T06** is split in two test functions: the GPU half (`gpu`-marked) and the unreachable-endpoint
   half (not marked, needs no GPU), as the lead decided. The "not configured" record is asserted
   in T01 (its `.env` has no `STD_LLM_URL`).
7. Extra tests beyond the T01-T07 table, from the plan's prose: no type found, native_array and
   delimited-never-suggested, reject, `;` and invalid-expression refusal in `set-context`,
   ClickHouse has no row key.
8. T01 reads "1,000 values ... plus 10% noise" as 1,000 values of which 900 are ESCO names and 100
   noise.

## Implementer (phase B)

Graphs: none needed (new modules `bindings/detect.py`, `bindings/confirm.py`); reuse found by
reading: `profile/profile.py` (source connections, `readonly=1`), `values/stream.py` (`Binding`,
`pg_query`, `ch_query` for the LIMIT 0 check), `vocab.py` (owner-only gate, now `require_owner`),
`events.record`, `db/ident.py`, `norm.norm_value`, `values/split.split_cell`.

### More choices (taken with the recommendation; the lead may overrule)

9. `suggest` events have `subject_kind='source_column'` and `subject_id='<db>.<schema>.<table>.
   <column>'`: the binding ID is not known before the event (`event_id` is NOT NULL, `std_app` has
   no right on the identity sequence). Confirm and reject events use the binding ID.
10. `set-context` records no event: `work.action_type` has no action for it and the plan names none.
    Open question for the lead: add an action by migration (recommended) so the owner's context
    decision is in the audit trail.
11. Extra file `bindings/confirm.py` (list, confirm, reject, set-context, `require_confirmed`):
    the plan names `detect.py` only; the owner-only commands need a home. The owner-only gate is
    `vocab.require_owner` (extracted from `vocab.approve`, same behaviour).
12. `std run --binding ID` checks the binding with `bindings.confirm.require_confirmed` ("binding
    not confirmed", exit 1); a confirmed binding exits 2 "not implemented in this version" until
    P1-S06 (lead decision).
13. `ch_context_dicts` is stored as written; its `count() = uniqExact(key)` check is not built.

## State at the usage-limit stop (2026-11-09)

Done: tests T01-T07 (+extras) written, ruff clean, TESTS_FAIL.md written from the server run
(17 failed, all "not implemented", log `~/std-run/c-s03-t1.log`, exit file `c-s03-t1.exit`).
Implementation written locally and ruff/mypy clean but NOT yet run on the server:
`bindings/detect.py`, `bindings/confirm.py`, `bindings/prompts/column_type_v1.txt`, CLI wiring in
`cli.py` (`bindings`, `run`), `vocab.require_owner`, `tests/unit/test_bindings_detect.py`.
No server run is going now (the L3 run finished; nothing left running).

Next step (exact):
1. Sync (bundle + checkout, see the brief) and run
   `flock /tmp/std-heavy.lock ... uv run pytest -q -p no:randomly --runxfail tests/contract/p1_s03 tests/unit`
   in the background; the refdb_loaded volume is now built, so T01/T02 should be faster.
2. Fix src until every P1-S03 test passes (unverified guesses to check first: `i.indkey::int2[]` in
   `ROW_KEY_SQL`; pty prompt matching `type exactly:`; the CH sample query; OpenAI-style
   `json_schema` for the GPU half, which cannot run here).
3. Run `bash scripts/guards/run_all.sh --cloud $(git merge-base origin/main HEAD)`; delete the
   `P1-S03` line of tests/pending.txt in the last commit; commit `IMPL P1-S03: ...`; write
   `.handoff/P1-S03.impl.md`.
Open questions for the lead: choices 1-13 above (esp. 10: no event for set-context).
