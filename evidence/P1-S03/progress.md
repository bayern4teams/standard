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

## Finished by the second agent (2026-11-11, PROCESS-1: tests first, then code)

Graphs: not used; the change is inside `bindings/confirm.py`, whose callers (`cli.py`) were read
directly (`validate_context`, `_ch_check`, `_pg_check` have no caller outside the file, by grep).

Owner decisions of 2026-11-11 applied: choices 1-13 stay; choice 10 is replaced by the action
`binding.set_context`; choice 13 is replaced by the `ch_context_dicts` check.

Built:
- `confirm.py` SQL through `psycopg.sql` (guard `check_sql_building`).
- `stdwork/0005_binding_set_context.sql`: `work.action_type` row `binding.set_context`
  (`applies_to_ref` false). `set-context` records it (actor type human, subject `binding`, the ID).
- ClickHouse `set-context` path: the `LIMIT 0` stream was used outside a `with` block and failed
  on every ClickHouse context ("Stream should be used within a context"); fixed.
- `ch_context_dicts` check on a ClickHouse binding, in `set-context` and again in `confirm`:
  `count() = uniqExact(key)` per entry; if one fails, the stored context has no
  `ch_context_dicts` (the ALIAS context is dropped), `columns` and `join` stay, the command
  goes on and prints the table and both counts.

Tests added (TEST commit 77e9228): `test_p1_s03_ch_context.py` (3 tests) and
`test_P1_S03_set_context_records_binding_set_context`; L3 proof in TESTS_FAIL.md.

Server runs (clone A, `pytest -q -p no:randomly --runxfail tests/contract/p1_s03 tests/unit`):
- `a-s03-1.log` (fe1a7c3): 2 failed, 440 passed in 130 s (GPU half of T06; a live-network unit
  test of refdata, see TESTS_FAIL.md).
- `a-s03-2.log` (897e294): 5 failed, 441 passed (the L3 run).
- `a-s03-3.log` (5660ae2, the final code): **1 failed, 445 passed in 2072.23s (0:34:32)**. The
  failure is the GPU half of T06. The migration changed the cache key, so `refdb_loaded` was
  rebuilt in this run and did not hit the 3600 s timeout. The log has no seed duration per type
  (not measured); the whole run took 34.5 min against 2 min on a built volume. Free disk on
  `/home` went from 73 GB to 59 GB (the new volume; nothing was deleted).

The four guesses of the first agent: `i.indkey::int2[]`, the pty prompt and the ClickHouse sample
query work (T07, T04, ClickHouse row-key test pass). The OpenAI-style `json_schema` request is
NOT verified (no model endpoint).

Not verified: the GPU half of T06 (stays `gpu`-marked, not skipped, not weakened); the mutation
gate and `verify.sh` were not run (the brief names the pytest command and the guards only).

### Choices of the second agent (small and local; the lead may overrule)

14. "The context for ALIAS is dropped" = the whole `ch_context_dicts` key is left out of the
    stored context when any entry fails (#126: the ALIAS then keys on the value alone). Other
    options: drop only the failing entry; refuse the whole `set-context`.
15. The command exits 0 in that case and prints the table with both counts. Other option: no
    message (rejected: a silent drop hides it from the owner).
16. The `binding.set_context` payload is `{sha256 of the file, context as stored}`; evidence is
    empty; `source_binding.event_id` is not changed (it holds the suggest/confirm/reject event).
    Other option: point `event_id` at the set-context event.
17. A `ch_context_dicts` entry must have exactly the text keys `name`, `table` (`db.table`),
    `key`, `attr`, `source_key`; anything else is refused before the database is asked. A
    database name with a dot is not supported (`ponytail:` comment).
18. On a PostgreSQL binding `ch_context_dicts` is stored as written and not checked (nothing reads
    it there; `ponytail:` comment). Other option: refuse it.
19. The test for the dropped ALIAS context uses a duplicate key that no source row references:
    a referenced duplicate would already be rejected by the join check.

## Red team round 2 (2026-12-08, head 87ee107)

Graphs: not used (re-read the changed region `validate_context`/`_check_texts` in
`bindings/confirm.py` and its callers directly; `values/stream.py` `_context_columns`).

Done:
- Re-ran the round-1 reproducers byte-level (`redteam/test_rt_round1.py`, 7 of 9 tests, the two
  round-1 PASSes CH-identifiers and the race deselected): the medium `;` finding (row 2) and the
  type-confused tracebacks (row 7) are fixed; rows 3 (`--` comment), 5 (forged `list` row) and
  10 (`confidence: true`) are unchanged FAILs; the two OWNER items re-recorded unchanged.
- Resolved round 1's DEFERRED: the owner model endpoint answers, `test_p1_s03_model.py`
  `2 passed in 9.64s` (`--runxfail`) — the `json_schema` request and prompt hash now verified.
- Attacked the fix with 4 new probes + 1 guard-scope probe (`redteam/test_rt_round2.py`,
  `4 passed`): shadow key `columns.ch_context_dicts` inside `_check_texts`'s `texts` map
  (defense-in-depth refuses it via the stream `CONTEXT_KEYS` whitelist — noted, not a finding);
  a legacy stored `;` context refused by `confirm`; a no-`;` comma join to another table with a
  1-row table accepted (LIMIT: the check enforces cardinality, not table scope — owner-written
  SQL by design); the full-width `；`/`\u0077` over-refusal control stores byte-exact.
- Contract+unit re-run myself: `48 passed, 2 errors` — T01/T02 LIMIT (fixture refuses: 7.9 GB
  free < 8.0 GB needed for the full load; the disk-bound case the brief named).
- Round-2 section written into `REDTEAM.md` (round 1 kept intact); raw outputs in `redteam/`.

Logs: `~/std-logs/rt-p1s03-r2-{repro,probes,contract,model}.log` (copies committed in `redteam/`).

Next / open: rows 3, 5, 10 stay FAIL for the implementer (all lows, none was claimed fixed);
round 3 re-runs exactly these. T01/T02 re-run needs ≥ 8 GB free on the data path. No src/tests
edited; no push (guard run logged after the commit).

## Round-2 fixes (implementer, 2026-12-08; red-team round-2 rows 3, 5, 10)

Graphs: not used (three known regions read directly: `validate_context`/`_check_texts`/
`list_bindings` in `bindings/confirm.py`, `model_vote` and the suggest report in
`bindings/detect.py`; the three repros lifted byte-level from `redteam/test_rt_round1.py`).

Done:
- TEST `f2bdda7` — `tests/contract/p1_s03/test_p1_s03_redteam2.py` (T90-T94, 8 tests) pins the
  three items: a `--` join refused on RT[1d]'s `same=True` world (all `skills` equal, so the
  count check cannot hide the finding — a noise-skills world refuses for the wrong reason and
  the pin would pass unfixed); `/*`, `*/` refused in expressions and in the `ch_context_dicts`
  texts; a `--` written as `\\u002d\\u002d` refused (decoded-value scan, the round-1 `\\u003b`
  lesson); the `ch_context_dicts` shadow key and any `columns` key outside the plan's context
  keys refused BY THE VALIDATOR (one clean line, never "refused by the database" — round-2 N1);
  RT[2c]'s newline-and-tabs column name: `std bindings list` and the `no type found:` lines
  print one line per row, six fields, hostile names as their quoted JSON spelling; RT[5]'s
  `{"confidence": true}` refused as outside the schema, `false` too, `0.7` and the int `1`
  still votes, `"0.5"` still not. Controls: single hyphen/en dash/`\\u0077` context stored
  byte-exact. RED: 7 failed, 1 passed (`~/std-logs/p1s03-r2fix-red.log`).
- IMPL (this commit) — `_check_texts`: refuses `--`, `/*`, `*/` beside `;` in every decoded
  context text, checks each entry under its own name (no merged map a `columns` key can
  shadow) and enforces the plan's context keys itself (the stream `CONTEXT_KEYS` whitelist
  stays defense-in-depth, 02 §Context). `render_field` (new, confirm.py; used by `list_bindings`
  and by the `no type found:` lines): a field holding a control character (or `\\x7f`, `\\u0085`,
  `\\u2028`, `\\u2029` — everything `splitlines` can split on) prints as its quoted JSON
  spelling, the `values.stream._escaped` pattern: one-to-one, never stripped, plain names
  unchanged. `detect.model_vote`: `isinstance(confidence, bool)` refused before the range rule;
  int/float and the range itself unchanged (wrong type takes the coded
  "the answer is outside the schema" error already used for out-of-range).
- GREEN: the new file 8 passed; `tests/contract/p1_s03 tests/unit` = **604 passed, 2 errors**
  (`~/std-logs/p1s03-r2fix-green.log`) — the two errors are the `refdb_loaded` fixture's own
  refusal (free disk 5.9 GB below the needed 8.0 GB, 03 §3 G2), the disk-bound case round 2
  row 0 recorded as LIMIT; not code. `tests/unit` alone: 571 tests, all in the green 604.
- The three round-1 repro nodes re-run byte-level from a scratch copy of `test_rt_round1.py`
  (mechanical `REPO`-path fix only; `~/std-logs/p1s03-r2fix-probes.log`, 3 passed): RT[1d]
  `--` in join: exit 1 stored {} (was exit 0 stored); RT[2c] list lines 9 forged row lines: []
  (was 10 lines, 1 forged) with RT[2b] names still byte-exact; RT[5] conf_bool exit 0
  suggested none vote {"error": "... outside the schema: {'entity_type': 'skill', 'confidence': True}"}
  (was suggested skill, vote without error).

Next / open: rows 15 and 16 stay OWNER (untouched); round-2 N3 (comma-join guard scope) stays
a Known-guard-limit note, not code. Disk: the 5.9 GB data-path figure is the concurrent
P0-S12 mutation gate's growth, above the 5 GB floor; nothing pruned.

## Red team round 3 (fix-verification, 2026-12-08)

### STATE

- Done: the three round-2 FAIL repros re-run byte-level as their pinned tests
  (`tests/contract/p1_s03/test_p1_s03_redteam2.py`: 8 passed, `redteam/probe-run6-round3-repro.log`);
  four new probes on the new code (`redteam/test_rt_round3.py`, `redteam/probe-run8-round3-probes.log`:
  4 passed) — N1 comment-marker boundaries + over-refusal control (all refused cleanly, em-dash/`*`/`/`/`-`
  context stored byte-exact); N2 refuse-consistency (`set-context` refuses, a legacy stored `--` context is
  refused by `confirm`'s re-validation, the `join`/`ch_context_dicts` shadow keys refused BY THE VALIDATOR);
  N3 renderer vs CR/VT/FF/ESC/NEL/U+2028/U+2029/DEL (one physical line per binding, 6 fields, JSON spelling,
  PG itself round-trips all eight names); N4 the 16-shape confidence lattice (bool/NaN/Infinity/null/string/
  out-of-range refused with one uniform error shape; 0.7/1/1.0/0/-0.0 vote; `-0.0` stored as `0.0` — jsonb
  round-trip, observation only). Diff review of `ab3f4b5`+`daf0f4e` clean (RT-ALL-04/06).
  Report: `REDTEAM.md` section Round 3 — 8 pass, 0 fail, 0 limit, 2 owner (rows 15/16 carried).
- Probe-side iterations (none a code finding): first probe run failed 3/4 on my own state pollution
  (stored control contexts vs `refusal_problem`), a missing `text` keyword in my CREATE, a stub KeyError;
  both runs committed (`probe-run7-round3-probes-first.log`, `probe-run8-round3-probes.log`).
- Next: nothing for the red team; rows 15/16 stay OWNER for the owner. No src/tests edited, no push.
- Graphs (E1): not used (three known regions read directly).
