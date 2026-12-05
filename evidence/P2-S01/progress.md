# P2-S01 progress

## Test writer

- Graphs: codebase-memory hints only; code found by reading `tests/contract/p1_s01` and `p1_s04_world.py` (owner-only pty helper).
- Done: `tests/contract/p2_s01/` (T01, T02 in four functions, T03), `P2-S01` in `tests/pending.txt`, `TESTS_FAIL.md`. Failure run on the server with `--runxfail`.
- Plan choices left open, handled so the tests do not guess:
  - Typed confirmation of `std model register` is not named: the helper types back whatever follows `type exactly: `.
  - The 4,000-dimension message is not named: the test needs `4000` or `4,000` and the word "dimension".
  - The command takes `--actor NAME --actor-type human` like the other owner-only commands (the plan line omits `--actor`).
  - T01 events use `suggestion.record` so the test does not need `model.register`; the migration file number is not used.
- Open questions: see the lead report.

## IMPL (implementer)

Graphs not used (small, known files; read directly). Server mode: tests run only via srv-test.sh.

- Done: `src/standard/migrations/stdwork/0011_ai.sql` (plan DDL, six action types, grants), `src/standard/models.py` (`std model register`, owner-only, typed confirmation `register model <key>`, 4,000-dimension refusal), `src/standard/cli.py` (group `model`), `P2-S01` removed from `tests/pending.txt`.
- Step tests: `srv-test.sh p2s01-impl-1 ... tests/contract/p2_s01`: 6 passed.
- Docs: none (no TECHNICAL_IMPLEMENTATION.md or ARCHITECTURE.md exists yet).
- Final: `srv-test.sh p2s01-impl-final -q -p no:randomly -n 4 tests/contract/{p2_s01,p1_s01,p0_s03,p0_s04,p0_s05,p0_s12} tests/unit`: `2 failed, 527 passed`; the 2 failures are P0-S12 owner-data gates (`docs/vocab/seniority-function.yaml` and the wikidata release missing on the server), not this step.

## Round: EXECUTE-2026-12-03 (trgm_threshold)

Test writer (owner decision #285 item 11, batched into stdwork migration 0018). Graphs not used: one column and its CHECK; the DDL was read in `0004_bindings_values.sql` (table, seed) and `0011_ai.sql` (the column), the style copied from `test_p2_s01_schema.py` (its `_work`/`_event` helpers) and `test_p1_s01_migration_0018.py`.
- Done: `tests/contract/p2_s01/test_p2_s01_trgm_range.py` — `test_P2_S01_trgm_threshold_between_0_and_1`: on INSERT into `work.match_policy_version`, 1.5 and -0.1 must fail with `psycopg.errors.CheckViolation`, while 0.0, 1.0 (BETWEEN is inclusive) and NULL (0011's "default") stay accepted; stored values are read back. `P2-S01` added to `tests/pending.txt`; failure row appended to `TESTS_FAIL.md`.
- Proof run (local, head before 0018): `1 failed in 3.49s` — `Failed: DID NOT RAISE CheckViolation`: 1.5 is currently accepted (missing behaviour, not a fixture error). Log: `~/std-logs/q1-p2s01-test.log`.
- Next: IMPL commit adds `CHECK (trgm_threshold BETWEEN 0 AND 1)` to 0018 (existing rows checked first) and removes the pending line.
- Open questions: none.

## Round: EXECUTE-2026-12-03 (#294 registry gate off) — Test writer (2026-12-05)

Graphs: not used (three pinned behaviours, all files read directly this session: models/__init__.py,
match/policy.py, match/tier3.py, the two world helpers).

- Done: retargeted the accepted P2-S01 pins to the #294 disabled state. `p2_s01_world.owner_run`
  never types a confirmation back (EOT to the pty; a command that still asks fails visibly) and
  `test_p2_s01_model.py` now pins `type exactly` never printed by `std model register`.
  `test_P2_S01_T02_same_model_key_twice_fails` keeps its assertions (comment cites #294). No test
  deleted. Unrelated assertions byte-identical (dims 4,000, owner-only exit 3).
- Proof (local): `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p2_s01/test_p2_s01_model.py
  tests/contract/p2_s06/test_p2_s06_family.py tests/contract/p2_s06/test_p2_s06_registry_off.py -q`
  → `4 failed, 2 passed in 8.27s`; both P2-S01 failures are `not registered: the confirmation was
  not 'register model <key>'` — the live gate, not a fixture error. Log: `~/std-logs/q1-registry-off-red.log`.
  Rows in TESTS_FAIL.md.
- No `tests/pending.txt` line (a1287bc precedent): these are ACCEPTED-step tests changing under an
  owner decision; they go red->green with the IMPL commit of #294 in the same batch. IMPL: comment
  out the typed confirmation in `models/__init__.py` (keep the code + a one-line note naming #294);
  the command and the `work.model` table stay, models usable from .env.
- Open questions: none.

## Round: EXECUTE-2026-12-03 (#294 registry gate off) — Implementer (2026-12-05)

Graphs: not used (three small gates, all read directly: `models/__init__.py`, `match/policy.py`,
`match/tier3.py`; `match/phases.py`, `cli.py` and the p2_s06/p2_s08/p2_s10 world helpers read too).

- Done: the three enforcement points of #294 are commented out (code kept verbatim, each block
  preceded by the owner note naming #294; the note line is wrapped at 100 chars because the single
  line is 125 and ruff line-length is 100 — the text is unchanged):
  - `models/__init__.py` `register()`: the typed confirmation (prompt, `input`, compare, refusal)
    — the command records the event and inserts the `work.model` row directly (table and command
    stay; `same_model_key_twice` still fails on the primary key).
  - `match/policy.py` `approve()`: the `unknown` refusal of recommendation models absent from
    `work.model`. The D26 family rule is NOT a #294 gate and stays, but it can now see unregistered
    keys, so it applies only to keys that have a `work.model` row (added `in known` guards —
    otherwise the old `known[...]` subscript was a KeyError on the newly-accepted path).
  - `match/tier3.py` `check_models()`: the `missing` model_key refusal AND the `SERVED_SQL`
    served_name-vs-`STD_LLM_MODEL` refusal (both `work.model` lookups of the tier-3 gate; the
    served name now comes straight from settings/policy — the function returns the policy tier-3
    key). The D26 family rule stays with the same `in families` guard for unregistered keys.
  - No unused import or variable stranded (`MODELS_SQL`/`SERVED_SQL` stay module constants read by
    the live/guarded code and by the comments); ruff check, ruff format --check and
    `mypy --strict src/` clean. `tests/pending.txt` has no line for these tests (a1287bc
    precedent, confirmed), untouched.
- Tests (local): `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p2_s01
  tests/contract/p2_s06 tests/contract/p2_s08 tests/contract/p2_s09 tests/contract/p2_s10
  tests/unit/test_models_client.py -q` → `4 failed, 102 passed in 1078.28s`
  (`~/std-logs/q1-registry-off-impl-full.log`). All of P2-S01, P2-S08, P2-S09, P2-S10 and
  `test_models_client.py` green — the test writer's p2_s08/p2_s09 shared-helper note verified.
- Still red, #294-related, NOT fixable inside my scope (lead decision needed):
  `test_P2_S06_T03_tier3_accepts_models_that_are_not_registered` — the two refusal asserts pass and
  `work.model` stays empty, but `assert count(*) FROM work.run == 1` fails: with `--phase tier3`
  the accepted P2-S08 code path (`match/phases.py::_need_endpoint`, "the model and family checks
  come first") probes the endpoint BEFORE `tier3.run` can write the run row, and the endpoint is a
  closed port here. The accepted, locked `p2_s08 T02` pins exactly the opposite for the same
  command (`exit 5`, `start <model> on the GPU`, no state change), so the two locked tests are
  mutually unsatisfiable on the closed-port path. Options for the lead: retarget the registry-off
  assertion (e.g. a stub endpoint that answers `/models` but is never asked), or decide #294 also
  moves the P2-S08 probe (which contradicts an accepted test). I touched neither locked test nor
  `phases.py`.
- Pre-existing failures unrelated to #294 in the required set, verified red on the HEAD baseline
  with my three files stashed (`~/std-logs/q1-head-baseline-gpu.log`, `3 failed in 4.64s`) and
  left unfixed: `p2_s06_gpu T02` (this host's `.env` llm endpoint answers, but the run stores no
  tier-3 suggestions — GPU/server-mode test, srv-test.sh domain; at HEAD it died earlier at the
  register gate), `p2_s06_gpu T04` (`STD_DECISION` endpoint HTTP 404 on `/models` on this host —
  `gpu_client` direct, identical in both runs), `p2_s06_tools T06` (offline probe container:
  `module 'psycopg_c.pq' has no attribute '__impl__'` — container image issue).
- Guards: `scripts/guards/run_all.sh --cloud $(git merge-base HEAD origin/main)` → 8/8 pass.
- Next: the lead's call on the registry-off T03 vs p2_s08 T02 conflict; server run of the gpu-marked
  tests via srv-test.sh.
