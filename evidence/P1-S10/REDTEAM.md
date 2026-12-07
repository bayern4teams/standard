See ../P1-S09/REDTEAM.md (combined round 1 for P1-S09 to P1-S12), verdict FAIL.

## Round 3 (re-check of the round-2 FAILs RT-9, RT-10 and of all earlier fixes; round-3 P1-S10), 2026-12-08

Code under test: branch `impl/phases-0-3`, server worktree `~/std-run/rt3-s10` at `83fd0cf` (bundle of
the branch; the two commits that landed during my round touch `tests/contract/p1_s03` and
`evidence/P1-S11` only, not `src/standard/writeback/`). Own probes: the round-2 files
(`../P1-S09/redteam/rt2_probes/`) and the round-3 file `../P1-S09/redteam/probe_r3.py` re-run at
this HEAD, plus my new file `redteam/probe_s10_r3_new.py`. Runs under
`flock /tmp/std-heavy-2.lock`, `uv run pytest -q -p no:randomly --runxfail -s`, server logs
`~/std-run/s10r3-*.log`; the `PROBE` lines and exit files are in `redteam/raw/`. Every number below
is from my own SQL in the probes (table SHA-256, `work.write_batch`, `work.write_history`).
Contract + regression + unit at this HEAD: `redteam/raw/s10r3-contract.log` (`37 passed`).
Graphs (E1): not used (the fix functions of `undo.py` were read directly).

### Verdict: FAIL — one new finding (RT-14); every round-1 and round-2 fix holds on its exact reproduction

| Item | Round 3 | Measured result (my own probes, `redteam/raw/`) |
|---|---|---|
| RT-1 (r1) | PASS | `probe_rt1`: 7-cell grid exit 0, apply 2 writes the late mapping, undo 2 + undo 1 exit 0 (`2 rows`, `127 rows put back, skipped: 0`). |
| RT-2 (r1) | PASS | keys `[id,skills]`, `[skills,id]`, `[skills]`: `confirm --in-place` exit 1 `bound_column_in_row_key ... Fix:`; flag set by hand: apply exit 1, table hash unchanged, 0 batches (all three). |
| RT-3 (r1) | PASS | chain3, cycle, same-entity, needs-review, related (both entities): 0 wrong IDs after apply 1 and apply 2, apply 2 idempotent, undo of batch 1 exit 0, table hash equals before apply. |
| RT-5 (r1) | PASS | real races: undo while apply holds the lock exit 1 `another std writeback command is running ... Fix:`; apply during undo exit 1; two undos `[0, 1]`; ClickHouse undo with the lock held exit 1, map unchanged, works after release. |
| RT-6 (r1, fixed 893ad6a) | PASS (19 sequences) | the file the S09 round 3 did not run: every order of 3 applies and undos (PG + in-place): WRONG-ID rows 0, STALE rows 0, rows differing from the model 0, reported skipped equals my count (e.g. `A B u1 u2`: `774 put back, 713 skipped`, model 713); refused orders leave the state unchanged, batch `done`. |
| RT-7 (r1, fixed 893ad6a) | PASS | in-place: 50 already put back, 7 hand-changed, 4 deleted, 2 hand-reset: `419 rows put back, rows skipped: 11` = 7+4; 0 written names left, 0 of 2 hand-reset rows keep the written ID; id_status: `5828 put back, skipped: 11`. |
| new refusal (r2 fix, rows left holding the name) | PASS, not fired wrongly | `probe_r3`: same1/same3 with 7 hand-changed, 4 deleted, 3 hand-reset, 5 away-and-back, 20 new rows: exit 0, `789/1189 put back, skipped: 11`, 0 history rows left holding the name; second undo exit 1, statuses unchanged. Not triggered in any of the 37+4 runs. |
| RT-9 (r2 FAIL) | PASS | `undo.py` uses the key names stored in `write_history.row_key` (`load_undo`): key set to `[id,note]`, `[note]`, `[note,id]`, `[skills]` and the reverse direction, chunks 7 and 100000: exit 0, 1000 rows put back, 0 rows holding the written name, table hash equals before apply (all 12). |
| RT-10 (r2 FAIL) | PASS | collisions (same1, same3, chain3, cycle, related, needs_review) x chunks 1/7/300/100000 (14 to 36 blocks): all 18 exit 0, `rows skipped: 0`, 0 rows differing from before apply, statuses `[undone, done]`; two-batch grid `u2 u1` restores the loaded table; `u1 u2`: u2 refused with the RT-6 message, no wrong value. |
| RT-12 (r2 LIMIT) | CLOSED (fixed) | the dangling part insert is refused by the trigger `work.raw_cell_parts_exist()`: `raw_cell: part_value_ids contains nonexistent observed_value 987654` — the crash path is unreachable, apply cannot see such a cell. |
| RT-4 (r1 LIMIT) | LIMIT, unchanged (re-verified) | N3: hand-set `skills_std_id=999` on 3 rows still holding the written name: undo exit 0, 0 IDs survive, hash restored (the plan's WHERE compares only the bound column). |
| RT-11 (r2 LIMIT) | LIMIT, unchanged (re-verified) | rerun of a finished-but-unrecorded undo with skipped rows: exit 1 `put back no row and skipped 11, so the batch stays done`. |
| RT-13 (r2 LIMIT) | LIMIT, unchanged (re-verified) | late homonym mapping: apply 2 rewrites the 300 rows of batch 1, undo of batch 1 refused with a Fix text, batch stays `done` (safe refusal). |
| key column renamed after apply (r2/impl LIMIT) | LIMIT, unchanged (re-verified) | undo exit 1, batch `done`, table unchanged, message a raw SQL caret line without Fix text (J11). |
| RT-8 (r1 OWNER, S11 scope) | carried (not mine to re-test) | — |

### New attacks of this round (mine, 3 probes on the regions of the round-2 fixes)

| # | Source | Severity | Status | Finding |
|---|---|---|---|---|
| N1 | RT-9 x RT-10 | — | PASS | collision layouts, then the DBA re-keys after the apply, chunks 7: undo exit 0, 1200 rows put back, skipped 0, 0 rows differ from the loaded table, hash restored (same3, chain3) — both fixes hold together. |
| RT-14 (N2) | RT-9 route | MEDIUM | FAIL | the row key changes *between two chunks of one batch*: apply with `STD_TEST_CRASH_AFTER_CHUNK=1` (chunk 1 committed, history shape `['id']`), `UPDATE work.source_binding SET row_key='{id,note}'`, resume apply (rest of the history shape `['id','note']`), `std writeback undo`: exit 0, `batch 1 undone, 1052 rows put back, rows skipped: 148`, batch statuses `[undone, done]`, 148 rows still hold the written name, table hash differs from before the apply, retry refused (batch `undone`). Cause: `undo.py::load_undo` reads the key names of the LAST history row only; rows of the other shape never join in `keys_statement`, `rows_statement` or `held_statement`, and the new refusal misses them (its join uses the same key shape). Same trigger class as RT-9 (a profile re-run after a re-keying), just landing between chunks. Fix: per-shape statement groups over `GROUP BY (SELECT jsonb_object_keys...)`, or refuse in `load_undo` when a batch's history holds more than one key-name set, with a Fix text, batch staying `done`. |
| N3 | RT-4 | — | PASS (measurement) | see the RT-4 row. |

### Guards and non-runs

`run_all.sh --cloud` at `83fd0cf`: run 1 7 of 8 (`check_test_quality` FAIL on
`tests/contract/p1_s03/test_p1_s03_redteam2.py` — the P1-S03 task's committed file, outside my scope;
`raw/guards-cloud-run1.log`); the S03 lead's fix `daf0f4e` then landed and the retry is 8 of 8 exit 0
(`raw/guards-cloud-run2.log`). Not run (lead: never): `scripts/verify.sh`, the mutation gate. Not run
this round: mode D variants, a real SIGKILL (N2 emulates the crash with the test seam), ClickHouse
beyond the lock probe and the contract tests (37 passed covers CH T01), a real profile re-run.

Round 3 counts: 11 pass, 1 fail (RT-14), 4 limit, 1 owner, 0 deferred.

## Round 4 (fix-verification of RT-14; attacks on the multi-shape undo), 2026-12-08

**Result: 5 PASS, 0 FAIL, 0 LIMIT, 0 OWNER.** (Carried, not re-run, unchanged: RT-4, RT-11,
RT-13 and the renamed-key-column LIMIT rows; RT-8 OWNER is S11 scope.)

Code under test: branch `impl/phases-0-3` at `d12f8bb`; the fix is `3335b82` (`undo.py`:
`load_undo` returns every key shape of the batch history in first-seen order; `row_key_join`
OR-groups them, parenthesized, into the not-history guard of `keys_statement`,
`rows_statement` and both `held_statement` counts), pinned by `471e10b`
(`tests/contract/p1_s10/test_p1_s10_redteam3.py` T90/T91). Method: the pinned repro file re-run
(`redteam/raw/s10r4-repro.log`: `2 passed in 18.59s`); my new file
`redteam/probe_s10_r4_new.py` re-run byte-level on the RT-14 route plus three new probes
(`redteam/raw/s10r4-probes.log`: `4 passed in 30.53s`, the `PROBE` lines quoted below); runs
under `flock /tmp/std-heavy-2.lock` with `.venv/bin/python -m pytest -q -p no:randomly -s`.
Every number is my own SQL or the CLI's own report. Graphs (E1): not used (`undo.py` fix read
directly). Docs: none.

| Item | Result | Measured (my own probes) |
|---|---|---|
| RT-14 (round-3 FAIL) — pinned repro re-run | PASS — fixed | T90/T91: `2 passed in 18.59s`. |
| RT-14 route byte-level (R0) | PASS — fixed | crash after chunk 1 exit 70 (`batch running, chunks 1/12`), re-key `[id,note]`, resume: history shapes `{('id',): 148, ('id', 'note'): 1052}` — the exact 148/1200 split round 3 measured as unrestored; `std writeback undo`: exit 0, `batch 1 undone, 1200 rows put back, rows skipped: 0`, 0 rows differing from the loaded table PER-ROW, 0 rows holding a written name, table hash restored; statuses `[undone, done]`, undo batch `done` with its `writeback.undo` event, history rows byte-unchanged (`assert_undone`); retry: exit 1, table unchanged. |
| N1, TWO re-keys in one 9-chunk batch (`[id]`→`[id,note]`→back to `[id]`) | PASS | the last history row is shape `[id]` while chunk 2's 222 rows carry `[id,note]` (shapes `{('id',): 678, ('id', 'note'): 222}`) — the round-3 bug classes (last-row default AND majority-shape) both in one batch; undo exit 0, `900 rows put back, rows skipped: 0`, per-row identical to the loaded table, hash restored, honest counts (`put back` == my history count), inert retry. |
| N2, degenerate OR-group: mid-batch re-key to the SAME shape, other name order (`[id,note]`→`[note,id]`) | PASS | `write_history.row_key` is jsonb (canonical order): the batch stores exactly the shapes `{('id',): 100, ('id', 'note'): 500}` while `load_undo` sees two `[id,note]`-equal arms in the OR-group; undo exit 0, `600 rows put back, rows skipped: 0` — 600 = my history-row count, no double counting in the UPDATE or the held counts, no false RT-6 refusal, per-row restored, inert retry. |
| N3, lock semantics over a mixed-shape batch | PASS | with the per-binding advisory lock (`0x57424B`, held by hand on a stdwork session — the same lock `undo.py` takes: "one lock for both databases, held until `work` closes"): `std writeback apply` refused exit 1 (`another `std writeback apply` is running for binding 2. Fix: ...`) and `std writeback undo` refused exit 1 (`another `std writeback` command is running for binding 2. Fix: wait for it, then run undo again`), batch stayed `done`, the written table unmoved; after `pg_advisory_unlock` the undo of the two-shape batch ran to full fidelity (`300 rows put back, rows skipped: 0`, hash restored) and the retry was inert — no false refusal from the new multi-shape code. |
| `run_all.sh --cloud $(git merge-base origin/main HEAD)` | 8 of 8, exit 0 | `redteam/raw/s10r4-guards-cloud.log` (guards run once for both rounds, on the final content of both evidence dirs). |

Method note (honest): the earlier probe runs failed on probe-side issues only — a missing
`p1_s08_world` in the file's own sys.path bootstrap, a unit-spec shape in my own helper, a
`fetchall`-vs-`fetchone` unpack, and two message-string literals that did not match the coded
texts (I asserted the undo's wording on the apply refusal, and missed the backticks in
`` another `std writeback` command is running ``); in every one of those runs the code's own
behavior was already the expected one (full restores, refusals exit 1 with the coded `Fix:`
text). The passing run quoted above is the committed file; the first and the passing run are
both committed (`s10r4-probes-first.log`, `s10r4-probes.log`).

Round 4 counts: 5 pass, 0 fail, 0 limit, 0 owner.
