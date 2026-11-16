# P2-S10 progress

## Test writer

- Graphs: not used (the step is small; code found by grep and reading `vocab.py`, `models/__init__.py`, `audit/pause.py`, the `stdwork` migrations and the P2-S01 tests).
- Done: `tests/contract/p2_s10/` (`p2_s10_world.py`, `test_p2_s10_approve.py` for T01 and T02, `test_p2_s10_guard.py` for T03), `P2-S10` in `tests/pending.txt`, `TESTS_FAIL.md`. Failure run on the server (`p2s10-test-1`): 10 failed, all for the missing command or `match/policy.py`.
- Run only needs the empty `refdb` and `work_db`; no `refdb_loaded`.
- Choices the plan leaves open (listed in `p2_s10_world.py`): recommendation.json keyed by entity type with the column names as keys; run.json as `{"sha256": {file: hex}}`; confirmation shape `approve policy <type> <8 hex>` (which hash is the sha8 is not tested); the grep guard reads `*.py` only; the tampered-report test proves the refusal by approving the restored report.
- Open questions: see the lead report.

## Implementer

- Graphs: not used (one command, one module; code found by grep and reading `models/__init__.py`, `bindings/confirm.py`, `audit/pause.py`, `vocab.py`, the stdwork migrations).
- Done: `src/standard/match/policy.py` (`approve`), `policy_command` and the `policy approve` options in `src/standard/cli.py`, the step line removed from `tests/pending.txt`.
- Reused, not moved: `vocab.py::require_owner` (owner gate, exit 3), `bindings/confirm.py::typed` (typed confirmation), `events.py::record`.
- `audit/pause.py` is unchanged; its `NEW_VERSION_SQL` copies only error_target, audit_rate, k, tier2/tier3 model, enabled_tiers (not the embedder, reranker, band, calibration, trgm_threshold), so a pause after an approval writes a version with those columns NULL. Question to the lead (the plan says the pause changes only `tier0_paused`).
- Server runs (srv-test.sh): `p2s10-impl-1`, `tests/contract/p2_s10` with `--runxfail`: 10 passed. `p2s10-impl-final` (p2_s10, p2_s01, p2_s02, p2_s03 orgkey and planted, p1_s14, unit): 592 passed, 10 failed: P2-S02 T01, T02, T04, T06 (model endpoints not running, expected) and six P1-S14 audit tests ("the Argilla client is not installed. Fix: run `uv sync --extra review`", server environment, not this step).
- Not run: `scripts/verify.sh --cloud --step P2-S10` and the mutation gate (lead's instruction: tests run on the server only).

## Red team (round 1)

- Graphs: not used. Done: `evidence/P2-S10/redteam/test_rt_p2s10.py` (probes, run on the server twice; the second run fixed my own folder reuse in the run.json cases), `redteam/raw/probes_run2.log`, `REDTEAM.md` (10 pass, 6 fail, 2 limit, 0 owner, 2 deferred). Step tests plus unit on the server: 564 passed.
- Open for the lead: F1 `audit/pause.py` column loss (high), F2 same-family models, F3 unchecked recommendation values, F4 Decimal traceback, F5 race message, F6 `policy.change` has no report link. Deferred: `verify.sh --cloud --step P2-S10`, `scripts/mutation_gate.py --step P2-S10`.

## Implementer (fix round 1)

- Graphs: not used (three small edits found by reading the red team findings and the code).
- Done: F1 `audit/pause.py::NEW_VERSION_SQL` copies the whole current row through `jsonb_populate_record` and sets only `version`, `tier0_paused`, `event_id` (no column list, so a new column is carried over; pause and resume share it). F2 family rule and F3 `k` / `enabled_tiers` checks in `match/policy.py`. F4 `cli.py::_rate` as the argparse type of `--error-target` (exit 2). F5 `UniqueViolation` on the version insert gives the "another approval ... retry" message.
- Not done on purpose: k <= 0, bands, calibration shape, role checks, F6 (owner items).

## Red team (round 2)

- Graphs: not used. Done: round 1 probes re-run (F1, F2, F4, F5 closed), `redteam/test_rt_p2s10_r2.py` (pause copy, `_rate`, family rule, unique-violation, type confusion; raw in `redteam/raw/probes_round2.log`), step tests (588 passed, 6 P1-S14 Argilla failures known), `REDTEAM.md` (15 pass, 5 fail, 4 limit, 2 owner, 2 deferred); round 1 moved to `redteam/rounds.md`.
- Open for the lead: F7 pause copy reads the frozen-column view (medium), F8 traceback for wrong JSON types, F9 wrong fix text for DB value errors, F10 family compare is case and space sensitive, F11 concurrent pause raw duplicate key. OWNER: F3 remainder, F6. Deferred: `verify.sh --cloud --step P2-S10`, `scripts/mutation_gate.py --step P2-S10`.
