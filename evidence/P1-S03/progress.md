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
