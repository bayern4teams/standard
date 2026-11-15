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
