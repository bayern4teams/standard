See ../P1-S09/REDTEAM.md (combined round 1 for P1-S09 to P1-S12, verdict FAIL; its Round 2
section is the re-check of the round-1 fixes and the source of RT-9 to RT-13). Rows below cover
this step's findings only: RT-2, RT-3, RT-8, RT-9, RT-10, RT-13 (the S09/S10/S12 findings and
their re-checks belong to those steps' red teams).

## Round 3 (re-check of the S11 rows of rounds 1-2 + new probes on the fix regions), 2026-12-08

Code under test: branch `impl/phases-0-3` at `83fd0cf` (fixes `ca7f9d6` RT-2, `9cb77aa` RT-3,
`74260c0`/`26b914a` RT-9/RT-10 all in range; `git log 714a45f..83fd0cf -- src/standard/writeback
src/standard/bindings` = mypy fix, P3-S07 lock-wait and P1-S03 changes, no undo/in-place change).
Probes ran HERE (this box, testcontainers), not on the old server: `redteam/probe_rt3_p1s11.py`
copied to `tests/probe_rt3s11/` for the run only and removed after, under
`flock /tmp/std-heavy-2.lock`, `PYTEST_XDIST_AUTO_NUM_WORKERS=1`. Raw `PROBE` lines:
`redteam/raw/b-rt3-probes.txt` (`22 passed in 106.90s`), step-suite re-run `raw/b-rt3-suite-rerun.txt`,
clean clone `raw/b-rt3-cleanclone.txt`. Graphs not used (E1): the fix regions are two known small
files (`undo.py` read whole, `pg.py`/`ddl.py`/`actions.py` read at the cited lines). Every number
is my own SQL (table hash, `work.write_batch`, `work.write_history`), not an implementer report (D1, I4).

**Result: 13 PASS, 0 FAIL, 1 LIMIT (carried RT-13), 0 OWNER (RT-8 closed by measurement), 1 DEFERRED.**

| # | Item | Round 3 | Measured (excerpt) |
|---|---|---|---|
| 1 | RT-2 (round 1 HIGH, round 2 PASS): re-check of the fix on the original reproduction, keys `[id,skills]`, `[skills,id]`, `[skills]` | PASS | `confirm --in-place exit 1: ... (bound_column_in_row_key). Fix: confirm without --in-place`; with `in_place_correction=true` set by hand, `apply exit 1 ... Fix: the owner confirms the column action without --in-place`, table unchanged, batches 0 (all three shapes) |
| 2 | RT-3 (round 1 HIGH): round-2 collision grid re-run verbatim (chain3, cycle, same-entity-other-case, name=`needs_review` spelling, name=`related` spelling of another entity), per_raw=300, chunk 300, apply twice | PASS | every case: `apply1 wrong 0; apply2 wrong 0 idempotent True; undo exit 0 restored True: batch 1 undone, 600-900 rows put back, rows skipped: 0` |
| 3 | RT-9 (round 2 FAIL): the exact round-2 reproduction (120 rows, per_raw=20, chunk 100, re-key to `[id,note]` by SQL after apply) + the 4-shape round-3 grid at chunk 7 (`id->id,note`, `id->skills`, `id,note->id`, `note,id->id`) | PASS | repro: `undo exit 0, statuses ['undone','done'], rows still holding the written name 0, table restored True: 120 rows put back, rows skipped: 0`; grid: history key names taken from the batch (`['id']` / `['id','note']` as written), `1000 rows put back, rows skipped: 0`, restored True in all 4 |
| 4 | RT-10 (round 2 FAIL): same-entity name (`ALPHA ONE` also a raw spelling), 300 rows per spelling, undo at the apply's chunk size 300 and 100000 | PASS | both: `undo exit 0: batch 1 undone, 600 rows put back, rows skipped: 0`; after undo `alpha one`=300, `ALPHA ONE`=300, rows with an ID=0, statuses `['undone','done']`, table hash = the one before the apply |
| 5 | RT-8 (round 1, was OWNER, code-reading only): crash an in-place batch mid-run (`STD_TEST_CRASH_AFTER_CHUNK=2`), re-confirm WITHOUT `--in-place`, apply again | PASS (closed, not OWNER) | batches `[(1, 'in_place', 'failed'), (2, 'id_status', 'done')]`, apply exit 0: `batch 2 done, 5 chunks, 92 rows updated`; rows holding a name 74 = only the two chunks committed before the crash (a resumed in-place write would name the whole table). `pg.py::batch_is_current` (P3-S07 F2) now supersedes a stale open batch — the owner question "refuse a resume when `case.in_place` differs" is the implemented behavior; nothing left to decide |
| 6 | RT-13 (round 2 LIMIT): mapping for a homonym added AFTER the apply (E0's written name `beta one` mapped to E1 whose name is `gamma one`), apply 2 | LIMIT (still open, measured) | after apply 2 the 300 rows apply 1 wrote are `('gamma one', 30, 'resolved')` (rewritten to E1); undo of batch 1 `exit 1 ... put back no row and skipped 300, so the batch stays done`. Stateless rule in `with_names` can only see keys that have a mapping at that moment; needs a design choice (carry the written names into the guard), stays a known guard limit |
| 7 | NEW (RT-9 route): forge a mixed key shape in one batch — admin SQL adds `{"bogus": 1}` to one `write_history.row_key` | PASS (guard holds) | `admin UPDATE on work.write_history refused: append-only table write_history: UPDATE is not allowed (design.md D35)` — the `load_undo` one-row key-shape reading is unreachable through any role; the RT-9 mixed-shape route needs a trigger bypass, not a re-key |
| 8 | NEW (RT-9 fix region): two in-place batches across a re-key — batch 1 with key `[id]`, binding re-keyed to `[id,note]`, late mapping, batch 2 with `[id,note]`; undo u2 (key `[id,note]`) then key back to `[id]` and u1 | PASS | `undo of batch 2 exit 0: batch 2 undone, 1 rows put back, rows skipped: 0`; `undo of batch 1 exit 0: 600 rows put back, rows skipped: 0`, final table hash = before both applies, statuses `['undone','undone','done','done']` — each undo uses its OWN batch's key shape |
| 9 | NEW (RT-10 fix region): the same-entity collision under a composite row key `[id,note]` (the `not_history` exclusion joins on the composite jsonb), chunk 7 | PASS | `undo exit 0, statuses ['undone','done'], table restored True: batch 1 undone, 500 rows put back, rows skipped: 0` |
| 10 | NEW (RT-9 + RT-7 fix regions): re-key after the apply AND 5 history rows hand-changed AND 4 deleted before the undo | PASS | `undo exit 0: batch 1 undone, 111 rows put back, rows skipped: 9` — 9 = 5+4 by my own SQL; 0 written-name rows left; statuses `['undone','done']` |
| 11 | NEW (RT-2 guard at the other door): action confirmed `--in-place` with key `[id]`; a profile re-run stores a row key CONTAINING the bound column before the next apply | PASS | `apply exit 1, batches 0, table unchanged True: error: ... (bound_column_in_row_key). Fix: the owner confirms the column action without --in-place` — `ddl.apply` re-checks `in_place_reason` with the CURRENT row key, before any DDL |
| 12 | Step suite re-run at `83fd0cf`, my own run (I4): `pytest tests/contract/p1_s11` | PASS | `9 passed in 42.28s`, 0 skipped; the RT-9/RT-10/RT-2 regression tests live under `tests/contract/p1_s10` + the p1_s04 unit test (their re-checks belong to the P1-S10 round-3 red team; my rows 3/4/1 reproduce them directly) |
| 13 | RT-ALL-01: clean clone (`git clone` + `uv sync --frozen`) + the step suite | PASS | `9 passed in 43.01s` — same counts as row 12 |
| 14 | Guards: `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` | 7/8, not this step | both runs (`raw/guards-cloud.log`, this commit's run) fail only `check_test_quality` on `tests/contract/p1_s03/test_p1_s03_redteam2.py:120/147/164` — three assert-less tests committed by the SIBLING `f2bdda7 TEST P1-S03`; a committed state of another step, not transient and not in P1-S11 paths; the other 7 guards pass, including `check_contract_untouched` and `check_sql_building` over the whole range |
| 15 | RT-ALL-02: mutation gate (`scripts/mutation_gate.py --step P1-S11`) | DEFERRED (local) | never run for this step (Q5 of `docs/implementation/local/EXECUTE-2026-12-03.md` lists P1-S11 among the never-assessed steps — it is the lead's gate, not a red-team fix re-check); exact command: `flock /tmp/std-heavy-2.lock uv run python scripts/mutation_gate.py --step P1-S11` (profile `deep`) |

Carried over, not re-tested here (not this step's fix): RT-4 (LIMIT), RT-6/RT-7/RT-11/RT-12
(S09/S10 rows, in the P1-S09/P1-S10 round-3 red teams' hands).

Tests read for weakening (row 12): no skip/xfail/marker games in `tests/contract/p1_s11/*`;
asserts compute expectations (e.g. `skipped_reported() == sum(n is None for n in want_names)`),
not copied from code output. Not attacked here (other steps / deferred): hostile identifiers
(RT-SQLI-01, identifier step), SIGKILL races (RT-DATA-04), ClickHouse, mode D, real profile re-runs.
Round 3 counts: 13 pass, 0 fail, 1 limit (RT-13 carried), 0 owner (RT-8 closed), 1 deferred.
