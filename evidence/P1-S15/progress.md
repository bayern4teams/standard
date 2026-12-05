# P1-S15 progress

## Test writer (2026-12-05)

Done:

- Full contract suite written under `tests/contract/p1_s15/` per the plan table (T01-T05):
  `test_p1_s15_exit.py` (T01 X1.1, T02 X1.2, T03 X1.3 + the P1-S09 grep guard),
  `test_p1_s15_verify.py` (T04, `full_verify`, the P0-S17 T03 pattern),
  `test_p1_s15_acceptance.py` (T05, `acceptance`, owner-gate pattern), `p1_s15_world.py` (the
  3-binding world), `conftest.py` (sys.path for the reused steps, as P3-S10's), `MUTATE.txt`
  (no M test, as P0-S17/P1-S10/P3-S10). `tests/pending.txt`: `P1-S15`.
- The world REUSES the locked helpers (F5): `p1_s04_world` (env, owner pty, logins),
  `p1_s06_world` (`spellings`), `p1_s08_world` (`prepare` pieces, plans, scripts, DBA parts),
  `p1_s09_world` (`make_raws` hostile spellings), `p1_s10_world` (`undo_ok`, `history_of`,
  `assert_undone`), `p1_s12_world` (chained-context pattern), `p0_s17` (`_read_only_proof`,
  03 §10). No world was re-invented; the decision units come from a REAL `std run`, not planting.
- RED proof: `1 failed, 3 passed, 1 deselected in 49.75s` (log `~/std-logs/q1-p1s15-red.log`,
  `--runxfail`, `-m "not full_verify"`). Green-by-reuse: T01, T02, T03 (the exit criteria already
  hold on the built phase — the honest reading, as P3-S10 recorded). Red: T05 (owner gate: the
  owner's stdwork at `STD_WORK_URL` is not reachable in the agent's context; the repo `.env`
  already holds `SRC_DIFFBOT_*`/`SRC_ZOOMINFO_*`). Not run by an agent: T04.
- Guards: `ruff check` clean, `check_test_quality`, `check_no_mocks`, `check_skips` OK;
  collection 5/5.

Choices the plan left open (recorded for the lead):

1. T05 evidence goes to `evidence/P1-S15/acceptance/<db>.json`, not the shared
   `evidence/acceptance-<date>/` of P0-S17 — a rerun must not touch an accepted round
   (`evidence/acceptance-2026-12-05/` is accepted; it stays untouched).
2. T05 pins the owner-only confirmations (bindings, `write_mode R`, 1-3 per source) as
   precondition GATES with the owner command names in the message, and automates only the
   `std run` + 03 §10 proof + the #101 batch check + the state-count evidence. The plan's
   "run by the owner" typing itself cannot be automated without faking the owner (02 §4).
3. The X1.3 guard matches the four words of the plan text (`CREATE TABLE AS`, `VACUUM FULL`,
   `CLUSTER`, `pg_repack`) case-insensitively with word boundaries over
   `src/standard/writeback/*.py`; it is clean on the current source.

Next: the IMPL/acceptance commits clear the `P1-S15` line in `tests/pending.txt` (the three
green tests are strict xpass while the line is in place — P3-S10's accepted precedent); the
lead runs T04 via `verify.sh`; the owner runs T05 (90-owner-actions.md §3 + the confirmations).

Open questions for the lead: none beyond the owner-run scripting of choice 2 (same item as
P3-S10 T04).

Graphs note (E1, #164): codebase-memory has no indexed project for this working directory (the
runtime reported it), so the reuse map came from `search_files`/reads over the locked step
directories — the graphs would have added nothing the greps did not.
