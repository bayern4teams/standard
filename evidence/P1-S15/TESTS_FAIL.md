# P1-S15 tests: result before the implementation (L3)

Run on this machine, clone `/home/bayern/Projects/standard`, branch `impl/phases-0-3`, code at
`46cd065` plus the new `tests/contract/p1_s15/` (tests only), command
`PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s15 -q
-p no:randomly --runxfail -m "not full_verify"`, log `~/std-logs/q1-p1s15-red.log` (2026-12-05):
`1 failed, 3 passed, 1 deselected in 49.75s`. No failure is an import typo or a fixture error.

An exit gate certifies the steps before it (as P3-S10 did): T01-T03 REUSE the locked worlds and
helpers of P1-S04/S06/S08/S09/S10/S12 and the behaviour they test is built, so they PASS on the
current code — that is the plan's sentence ("Full `verify.sh` passes"), not a missing behaviour.
Only T05 is red, and it stays red until the owner runs it (the owner-gate pattern of P0-S17 T04).

| Test | Result on the current code | Reason |
|---|---|---|
| T01 `..._second_run_needs_no_matcher_on_any_of_the_three_bindings` | passes (green-by-reuse) | fresh fixture with the 3 bindings (PG atomic, PG JSON-array, CH chained context); `std run` twice; the second `work.run.matcher_calls` is 0 for every tier of every binding, while the first run evaluated >0 (X1.1 — the built P1-S06 engine) |
| T02 `..._apply_then_undo_gives_every_binding_its_table_back_exactly` | passes (green-by-reuse) | apply + undo on all 3 bindings; P1-S10 T01 snapshots equal (SHA-256 of the sorted rows with all columns on PostgreSQL `t` and `m`; the ALIAS-column reading and `std.map` on ClickHouse); `write_batch`/history bookkeeping by `assert_undone` (X1.2 — the built P1-S09/S10/S12 engine) |
| T03 `..._apply_clones_no_table_and_the_writeback_guard_passes` | passes (green-by-reuse) | `relfilenode` of `public.t`/`public.m` unchanged across apply, active `system.parts` of the ClickHouse table unchanged, and the grep guard over `src/standard/writeback/` finds no `CREATE TABLE AS`, `VACUUM FULL`, `CLUSTER` or `pg_repack` (X1.3 — the built engine; guard patterns per the P1-S09 step text) |
| T04 `..._full_verify_passes_with_zero_skipped` (`full_verify`) | not run by an agent | it runs `scripts/verify.sh` itself; the lead runs it, as P0-S17 T03 and P3-S10 T04 (marker `full_verify`, `STD_VERIFY_NESTED=1`, no recursion) |
| T05 `..._run_on_every_source_database_in_mode_r_writes_nothing` (`acceptance`) | `Failed: P1-S15-T05 owner gate: the owner's stdwork at STD_WORK_URL is not reachable (OperationalError: connection failed: connection to server at "127.0.0.1", port 5433 failed: Connection refused) — start the owner's stack before the acceptance (90-owner-actions.md §3)` | the gate. The repository's `.env` holds the owner's `SRC_DIFFBOT_*` and `SRC_ZOOMINFO_*` blocks, so the G-SRC check passed, but the owner's stdwork is down in the agent's context and an agent never runs acceptance against the owner's databases. The test then pins (as gates, never faking them): profiled + `write_mode = 'R'` + 1-3 confirmed bindings per source, and it automates only `std run` + the 03 §10 no-write proof + 0 new `write_batch` (#101) + the state-count evidence. It stays red until the owner's run (agent rule, SERVER MODE) |

With `P1-S15` in `tests/pending.txt`, a passing test is a strict xpass in a normal run — exactly
the situation P3-S10's TESTS_FAIL.md recorded: the implementer (or the lead at acceptance)
removes the line, and the three green tests then run for real.

## What the plan demands that no test asserts (owner-only, per the role card)

- "confirm 1-3 bindings with the owner (owner-only commands, run by the owner)" — the
  `std bindings confirm`, `std writemode confirm --mode R` and `std actions confirm` on the
  owner's sources are typed by the owner in a terminal (02 §4, #101). Writing a test that faked
  them would violate the plan; T05 pins their OUTCOME on the owner's stdwork as a precondition
  and names the commands in its gate message. This is a question recorded for the lead, not a
  choice: if the lead wants the owner-run itself scripted, it belongs in `tests/acceptance/`,
  which does not exist yet (same open item as P3-S10 T04).
- The step's new evidence location: `evidence/P1-S15/acceptance/<db>.json` (this step's folder,
  not the shared `evidence/acceptance-<date>/` of P0-S17, so a rerun cannot touch an accepted
  round) — progress.md, choice 1.
