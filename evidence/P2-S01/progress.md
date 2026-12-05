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
