# P1-S10 progress

## Test writer

### STATE (2026-11-13, tests finished; nothing is running on the server)

- Done: `tests/contract/p1_s10/` (`conftest.py`, `p1_s10_world.py`, `test_p1_s10_pg.py` T01 x2, T02, T03, T04; `test_p1_s10_ch.py` T01 x2; `test_p1_s10_refuse.py` 3 extras; `MUTATE.txt`), `P1-S10` in `tests/pending.txt`, ruff clean.
- Server clone B at `1c718b2`: `b-s10-test-1.log`: `10 failed in 47.20s`, all at the unbuilt undo (see `TESTS_FAIL.md`); probe `b-s10-probe-1.log` (T02 body with a hand-made undo) passed. Left on the server: the logs, the untracked `tests/contract/p1_s10/probe_s10_t02.py` in clone B (not collected).
- Next: nothing for the test writer; the implementer starts from `TESTS_FAIL.md`.

Graphs (E1): not used (the plan section, the helpers of P1-S04, S08, S09, S11, S12 and the write-back code of `pg.py` for the key shapes were read directly).

### Choices (the plan leaves them open; each taken with the simplest reading; the lead may overrule)

1. **CLI options** are the plan's `--binding ID --batch BATCH_ID` (`docs/implementation/02-stack-and-layout.md` line 266 still says `--event EVENT_ID`; the plan step wins, 02 needs a fix).
2. **Owner-only**: like `std actions confirm`: `--actor NAME --actor-type human`, a terminal, and the typed confirmation `confirm undo <binding> <batch>` after `type exactly: `. Without a terminal: exit 3 and "owner-only" in the message (02 §4).
3. **Where the skipped count is reported**: an integer under a key that contains `skipped` in the payload of the `writeback.undo` event, else the number next to the word `skipped` in the printed text (T02: rows, not keys; T03: rows). The plan says only "reported".
4. **Worlds**: PostgreSQL id_status = `p1_s09_world.world`, in-place = `p1_s11_world.world`, ClickHouse = `p1_s12_world.ch_world` (mode D, apply and undo run as the restricted app user). No new fixture stack.
5. **T01 snapshot**: SHA-256 of the text of all rows of `public.t` with all columns (the DBA's two new columns included, NULL before apply), sorted by row text. ClickHouse: the rows `(id, skills, <col>_std_id, <col>_std_status)` read by name, as before apply (an empty map), plus `std.map_<b>` content and the dictionary state.
6. **T02** uses `remap` (P1-S12 helper): the even values get another result in B. A row whose key B changed keeps B's result and counts as skipped; any other row (B left A's result) goes back to (NULL, NULL), because A's `old_entity` is NULL.
7. **T03**: the 5 rows changed by hand are chosen among the replaced rows; only their bound column is asserted (manual value). Every other row, all four columns, is exactly as loaded, so the undo of an in-place batch must also put back ID and status of the replaced rows (see open question 1).
8. **T04** is run after an apply and its undo (the trigger already exists since P1-S09, so a bare `DELETE` test would pass today and prove nothing for this step): DELETE and UPDATE of `write_history`, DELETE of `write_history_key`, as admin and as `std_app`, all fail, and the history of the batch is the same before and after the undo (no history row deleted or changed).
9. **Bookkeeping asserted for every undo** (the plan's last bullet): original batch `undone`, exactly one new batch `kind='undo'`, `status='done'`, whose `event_id` is a `writeback.undo` event; history rows of the original batch unchanged. The undo's own rows in the history tables, if any, are not asserted.
10. **Extras** (file `test_p1_s10_refuse.py`): no terminal gives exit 3 and changes nothing; a second undo of an `undone` batch and an undo of an unknown batch exit non-zero, name the batch, change nothing (the status `undone` implies it); an apply after an undo writes the same result again and its history keys have no `old_entity` (an undone batch is not the "previous done batch").
11. **MUTATE.txt** lists no module and no test (the table marks no test M, and a module without an M test fails the gate), as P1-S08, P1-S09, P1-S12.

### Open questions for the lead

1. **In-place undo and ID/status.** The plan says only `SET "<col>" = old_value WHERE <row_key> AND "<col>" = new_value`, but T03 says "all others are restored exactly" and T01 hashes all columns. An in-place batch also wrote ID and status (same UPDATE). Recommendation: the undo sets ID and status back in the same UPDATE (from the `old_entity` of the key whose raw value is `old_value`, NULL if none), and for a row skipped because someone else changed the value it leaves ID and status alone (not asserted by the tests).
2. **Report of the skipped count** (choice 3). Recommendation: the payload key `rows_skipped` of `writeback.undo` and the printed line `rows skipped: N`.
3. **Confirmation text** (choice 2). Recommendation: keep `confirm undo <binding> <batch>`.
4. **Undo of a batch that is not the newest** on ClickHouse (map rebuilt from this batch's `old_entity` wipes later batches): not tested, the plan is silent. Recommendation: refuse if a newer `done` batch of the binding exists, or document it.
5. **Mutation**: recommend marking T01 and T03 M and listing the undo module (MUTATE.txt is locked, the lead decides).
6. `docs/implementation/02-stack-and-layout.md` line 266 says `--event EVENT_ID` (choice 1).

### What the implementer must know

- Command: `std writeback undo --binding ID --batch BATCH_ID --actor NAME --actor-type human`, owner-only (terminal and typed `confirm undo <binding> <batch>`; no terminal: exit 3, "owner-only command"). Today `main` answers "not implemented" (exit 2) for `undo`; `cli.py` `built = command in ("plan", "apply")` and `tests/unit/test_bindings_actions.py::test_writeback_undo_is_still_unbuilt` must change with the step.
- A batch that is not `done` (already `undone`, unknown ID, other binding) is refused: non-zero exit, message names the batch ID, nothing changes.
- PostgreSQL `id_status`: per `write_history_key` row, UPDATE the two columns back to `old_entity` (`{entity_id, status}`; NULL old_entity gives NULL and NULL) where the row's key (raw value and context, as apply matches it) still has the `new_entity` values. Count the rows not touched as skipped. Chunked as apply is (the table is large).
- PostgreSQL `in_place`: per `write_history` row, `SET col = old_value WHERE row_key AND col = new_value`; ID and status too (open question 1); rows where the value is no longer `new_value` are skipped and counted. T03 also needs the non-replaced rows of the same batch (narrower, related) to be restored through the history keys.
- ClickHouse: rebuild `std.map_<b>` from the `old_entity` of the batch (empty if all NULL), exchange it in, reload `dict_<b>`, check the dictionary as apply does; ALIAS columns then show the earlier state. Runs as the restricted app user (mode D grants of the plan).
- Bookkeeping: new `write_batch` of kind `undo` with an event `writeback.undo` (`events.record`, the `owner_only` flag of that action is `false` in `0001_core.sql`), original batch `status = 'undone'`; no DELETE or UPDATE on history rows (`rows_updated` is the only counter).
- After an undo, the next `apply` must work: it takes the old content from the previous `done` `id_status`/`in_place` batch only, so the undone batch is not used (history keys of the new batch have no `old_entity` in the test's fixture).
- Test helper pieces the tests import by name (do not rename): `p1_s09_world` (`world`, `oracle`, `compare`, `assert_all_written`, `assert_unchanged_columns`, `connect`, `scalar`, `work_rows`), `p1_s11_world` (`world`, `entities`, `Unit`, `exact`, `english`, `spellings`, `source_rows`), `p1_s12_world` (`ch_world`, `plant`, `remap`, `read_atomic`, `map_content`, `assert_dictionary_loaded`, ...).

## Implementer

### STATE (2026-11-13)

- Done: `src/standard/writeback/undo.py` (new), refactors in `pg.py` (`row_key_expression`, `between_chunks`) and `ch.py` (`require_dictionary`, `rebuild_map`, shared by apply and undo), `cli.py` (`undo` options, built), unit tests `tests/unit/test_writeback_undo.py`, `tests/unit/test_bindings_actions.py`.
- Running: nothing. `b-s10-impl-1.log`: 495 passed (10 p1_s10 + unit, `--runxfail`). `b-s10-impl-2.log` (regression p1_s09, p1_s11, p1_s12, unit): 523 passed. Guards (`run_all.sh --cloud`): exit 0.
- Next: nothing; the red team and the lead decide. Not run: `scripts/verify.sh` and the mutation gate (the lead said never to run them here).

Graphs (E1): not used; the code was read directly (pg.py, ch.py, ddl.py, actions.py, cli.py).

### Choices (all from the lead's decisions or the simplest reading)

1. No migration: `0009_write_history.sql` already allows `kind='undo'`, status `undone` and UPDATE of `write_batch` by the app user.
2. Options `--binding --batch --actor --actor-type human`; text `confirm undo <binding> <batch>`; checks (batch exists, belongs to the binding, is `done`, kind id_status/in_place) come before the typed confirmation.
3. PostgreSQL id_status: per chunk one statement over the batch keys: restore (ID, status) to `old_entity` (NULL if none) where they still equal `new_entity`; a row of a key of the batch that holds neither value counts as skipped (rows that already hold the old value, e.g. restored earlier in the run, are not counted).
4. In place: the same key statement (rows not replaced) plus a row statement over `write_history` (restores the bound column, ID and status of the key the old value had); skipped = key skips + history rows not put back.
5. The event `writeback.undo` and the `undo` batch (done, chunks_total = chunks run) are written at the end in one transaction (the event holds `rows_skipped`); a crash in the middle leaves no record, a re-run finishes the work (rows already put back are not counted again). Also `rows_restored` and `undone_batch` in the payload; printed `rows skipped: N`.
6. ClickHouse: refused when a newer `done` id_status/in_place batch of the binding exists; otherwise the map is rebuilt from the batch's non-NULL `old_entity` values with the same `rebuild_map` as apply.
7. Mode D wait between chunks: shared `pg.between_chunks`; a timeout stops the undo with an error and no record (re-run).
8. Known limits (ponytail comments): undoing a batch whose predecessor was undone restores the predecessor's values; ClickHouse restores only keys of the batch.

## Implementer, red-team round (2026-11-14)

### STATE

- Done and committed (893ad6a): RT-7 held count once before the chunks (locked T03 passes again), RT-6 refusal. `b-rt6-1.log`: new test fails before (1 failed, 1 passed); `b-rt6-2.log`: tests/regression + p1_s10 pg `15 passed`.
- Final run `~/std-run/b-rt6-3.log`: `3 failed, 555 passed in 423.76s`; the 3 are the unit tests below (KeyError), nothing else. Guards `run_all.sh --cloud`: 8 of 8 pass.
- Open (lead): `tests/unit/test_bindings_actions.py::test_in_place_reason[change0..2-None]` fail with `KeyError: 'column_name'`: the RT-2 rule reads `row["column_name"]`, the unit test `OK` dict has no such key (L1: not edited). Needed change: add `"column_name": "skills"` to `OK`.
- Exact next command: none for the implementer; after the unit test input is added by the lead, run `tests/unit/test_bindings_actions.py` on the server.
Graphs: not used.

## Implementer, red-team round 2 (2026-11-14): RT-10, RT-9

### STATE

- Done: tests committed (acb3a07, failing before: `b-rt10-1.log`). Code (RT-10: the key statement skips rows of the history, the row statement owns them, so no row is put back by both statements of one chunk and moved into another block range; RT-9: the undo builds the row key from the key names stored in `write_history.row_key`, the history stores them, so no migration; both: an in-place undo that ends with history rows still holding the written name is refused, batch stays `done`). `b-rt10-2.log`: tests/regression + p1_s10 + p1_s11 `31 passed`.
- Next: final run `b-rt10-3` (regression, p1_s09..s12, p1_s04, unit), guards, report `.handoff/P1-S10.impl.md`.
- Limit: if a key column of the batch was dropped since, the undo fails with a SQL error before it changes anything (no Fix text).
- Graphs: not used.
- Final run b-rt10-3: 3 failed (tests/unit/test_writeback_undo.py called keys_statement/rows_statement with the old signature), 559 passed; fixed by making the key names optional; rerun b-rt10-4.

## Red team round 3 (2026-12-08): RT-14 found, all fixes hold

### STATE

- Done: re-ran the round-2 and round-3 probe files of P1-S09 plus my new file at the branch tip
  (`83fd0cf`, server worktree `~/std-run/rt3-s10` from a bundle); contract + regression + unit
  (`37 passed`, `redteam/raw/s10r3-contract.log`); RT-6 (19 sequences) and RT-7 re-run here (the
  S09 round 3 left them NOT RUN) — both PASS. Report: `REDTEAM.md`, section Round 3.
- New FAIL RT-14 (MEDIUM): a re-key landing between two chunks of one in-place batch (crash,
  `UPDATE work.source_binding SET row_key`, resume) leaves the history with two key shapes;
  `undo.py::load_undo` reads the names of the last history row only, so the undo exits 0 and marks
  the batch `undone` with 148 of 1200 rows still holding the written name. Repro:
  `redteam/probe_s10_r3_new.py::test_n2_rekey_between_chunks_of_one_batch`, raw
  `redteam/raw/s10r3-new2.probe.txt`. Needs the implementer (or the lead as OWNER, #154).
- Closed: RT-12 (the trigger `work.raw_cell_parts_exist()` refuses the dangling-part insert).
  Carried: RT-4, RT-11, RT-13, renamed-key-column (all re-verified unchanged), RT-8 (S11).
- Guards: run 1 7 of 8 (P1-S03's committed test file, not mine; both runs logged in `redteam/raw/`),
  retry after `daf0f4e` 8 of 8 exit 0.
- Next: nothing for the red team; RT-14 goes to the implementer/lead. If it is fixed, the exact
  re-check command: `std-server run 'cd ~/std-run/rt3-s10 && flock /tmp/std-heavy-2.lock
  uv run pytest -q -p no:randomly --runxfail -s tests/probe_s10r3/test_probe_s10_r3_new.py'`.
- Graphs (E1): not used (the fix functions of `undo.py` read directly).

## Implementer, red-team round 3 (2026-12-08): RT-14 fix

### STATE

- Done: tests (commit 471e10b): `tests/contract/p1_s10/test_p1_s10_redteam3.py` T90/T91 pin the
  repro of `redteam/probe_s10_r3_new.py::test_n2_rekey_between_chunks_of_one_batch` with full
  fidelity assertions (every row back, honest counts, inert retry). RED at 1138107
  (`~/std-logs/s10-rt14-red.log`): the undo exits 0 with 148 of 1200 rows still holding the
  written name and the retry refused — the red team's exact numbers.
- Fix (`src/standard/writeback/undo.py`): `load_undo` now carries every key shape present in the
  batch's history in first-seen order (the history rows stay append-only and byte-identical, D35:
  each row's `row_key` already records the shape of its own chunk); a new `row_key_join` builds
  one parenthesized OR-group over the shapes and `keys_statement` (its not-history guard),
  `rows_statement` and both `held_statement` counts join each history row under the key
  expression of its own shape — a jsonb row key equals only the expression over its own key
  columns. Pitfall hit while fixing: an unparenthesized OR-group silently changes the join
  (AND binds tighter) — the RT-14 refusal then fired on an already-restored table; the
  parenthesis is part of the fix (locked by T90 and the unit statement tests).
- GREEN: `~/std-logs/s10-rt14-green2.log`: 583 passed = the full p1_s10 contract suite (12,
  incl. T90/T91) + full `tests/unit` (571) at the fix (unit run with the machine's exported
  `STD_*` un-set: hermetic config tests; unrelated to this step, see the same 11 in
  `s10-rt14-green.log` on a dirty env). Red-team probe node re-run from a scratch copy at the
  fix tip (never in `tests/`): passes — exit 0, 1200/1200 rows put back, hash restored
  (`~/std-logs/s10-rt14-probe.log`).
- Next: nothing for the implementer; the red team re-checks with its own command.
- Graphs (E1): not used (no indexed project for this workdir); `undo.py` read directly.

## Red team round 4 (fix-verification of RT-14, 2026-12-08)

### STATE

- Done: pinned repro re-run (`tests/contract/p1_s10/test_p1_s10_redteam3.py`: 2 passed,
  `redteam/raw/s10r4-repro.log`); my new `redteam/probe_s10_r4_new.py` (`redteam/raw/s10r4-probes.log`:
  4 passed): R0 the RT-14 route byte-level (shapes {('id',):148,('id','note'):1052} — round 3's exact
  unrestored split — now `1200 rows put back, rows skipped: 0`, per-row restored, honest counts, inert
  retry); N1 TWO re-keys in one batch, last-row shape `[id]` with the odd chunk `[id,note]` in the middle
  (900/0 back); N2 the degenerate OR-group (`[id,note]`→`[note,id]`, jsonb-canonical, overlapping arms:
  600/0 back, no double counting, no false refusal); N3 hand-held advisory lock: apply AND undo both
  refused with the coded Fix text, batch `done`, written table unmoved, full-fidelity undo after release.
  Report: `REDTEAM.md` section Round 4 — 5 pass, 0 fail, 0 limit, 0 owner. RT-14 is CLOSED.
- Probe-side iterations only (bootstraps, own-helper shape, unpack, message literals) — committed as
  `s10r4-probes-first.log` next to the passing run.
- Next: nothing for the red team; carried LIMIT/OWNER rows unchanged (RT-4/11/13, renamed key column, RT-8/S11).
- Graphs (E1): not used (`undo.py` fix read directly).
