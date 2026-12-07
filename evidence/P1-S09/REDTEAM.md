# Red team, combined round 1: P1-S09, P1-S10, P1-S11, P1-S12

Branch `impl/phases-0-3` at `2bab5c3`. Probes ran on the test server, clone B at HEAD, outside the repo
(`~/std-run/probe-rt/`, raw logs `~/std-run/b-rt-1.log`, `b-rt-2.log`). The probe files were removed from the clone after the runs.
Every number below is from my own SQL in the probes (table SHA-256 before and after, row counts), not from the implementers' reports.

## Verdicts

| Step | Verdict | Why |
|---|---|---|
| P1-S09 (PG write-back) | FAIL | RT-1: unmapped part of a multi-value cell crashes `apply` with `KeyError` (nothing written). |
| P1-S10 (undo) | FAIL | RT-2 and RT-3 (undo reports success, table not restored, batch marked `undone`), RT-5 (ClickHouse undo ignores the binding lock). |
| P1-S11 (in-place) | FAIL | RT-3 (a row is replaced twice in one apply, gets the wrong entity ID, cannot be undone), RT-2 (bound column is the row key). |
| P1-S12 (ClickHouse refresh) | PASS | No finding against apply itself. The ClickHouse undo lock gap (RT-5) is in `undo.py` (S10). |

## Findings

| # | Step | Severity | Status | Finding |
|---|---|---|---|---|
| RT-1 | S09 | MEDIUM | FAIL | Multi-value `apply` crashes with a Python traceback when a `raw_cell` part has no open `value_mapping` (observed but not yet matched). |
| RT-2 | S11 / S10 | HIGH | FAIL | In-place on a column that is part of the row key (a text primary key): apply works, undo says `undone, 0 rows put back, rows skipped: 6` and the table is not restored. |
| RT-3 | S11 / S10 | HIGH | FAIL | Chain: the name of entity A equals an exact-resolved raw spelling of entity B. Rows moved to a later block by the UPDATE are replaced a second time in the same apply. |
| RT-4 | S10 | LOW | LIMIT (plan wording) | In-place undo overwrites a hand-changed ID or status when the bound column still holds the written name. |
| RT-5 | S10 | MEDIUM | FAIL | ClickHouse `undo` takes no advisory lock, so it runs while an `apply` of the same binding is running. |
| RT-6 | S10 | MEDIUM | KNOWN LIMIT (implementer choice 8) | PostgreSQL: undo A (skips rows B changed), then undo B restores A's values although A is undone. |
| RT-7 | S10 | LOW | FAIL (report only) | In-place undo counts history rows already put back by an earlier, interrupted undo as skipped; phantom history rows (crash between history commit and UPDATE) are counted as skipped too. |
| RT-8 | S11 | LOW | OWNER (decision) | A resumed in-place batch keeps writing names after the owner re-confirmed the action without `--in-place` (kind comes from the batch). |

### RT-1 (S09, MEDIUM): `KeyError` in `target_mapping`

Reproduction: `cells_world` (P1-S09 multi test world), then insert `observed_value 9999` without a mapping and a `raw_cell` with
`part_value_ids = {9999}`, `split_status = ok`; run `std writeback apply`.
Raw output: `RT1 exit 1 ... pg.py", line 512, in write_back ... start_batch ... KeyError: 9999`; `RT1 rows written 0`.
No data changed (the crash is before `record_batch`). The user sees a traceback, no fix text (J11). Reachable when a match run
stopped half way (observed values exist before their mapping rows, `match/pipeline.py` is the only writer of `value_mapping`).
Fix: `src/standard/writeback/pg.py::target_mapping`, multi-value branch: build `parts` from a `LEFT JOIN` (or `.get`) and read an
unmapped part as `needs_review` with no ID (as `cell_entity` already does for an unclear cell). The atomic branch already skips unmapped values.

### RT-2 (S11/S10, HIGH): bound column is in the row key

Reproduction: `public.t` with `PRIMARY KEY (skills)` (the bound column), in-place confirmed, 6 exact units; apply, then undo.
Raw output: apply `batch 1 done, 1 chunks, 6 rows updated`; undo `batch 1 undone, 0 rows put back, rows skipped: 6`; table SHA-256 differs from the one before apply.
Cause: `pg.py::row_key_expression` reads the key from the current row, so after the update the key holds the new value and no
`write_history.row_key` matches in `undo.py::rows_statement`. `actions.py::in_place_reason` does not refuse a column that is in `row_key`.
The batch is marked `undone` and cannot be retried. A text primary key (a lookup table) is a normal case.
Fix: `src/standard/bindings/actions.py::in_place_reason` returns a reason when `column_name in row_key` (and `ddl.apply` refuses
before any write); defence in depth: `undo.py::undo` must not mark a batch `undone` when `restored == 0` and `skipped` is not 0.

### RT-3 (S11/S10, HIGH): double replacement inside one apply

Reproduction (`s11.world`, `per_raw=2000`, `--chunk-rows 100`): unit 1 raw `alpha one` is exact for entity E0 with the name
`beta one`; unit 2 raw `beta one` is exact for entity E1 with the name `gamma one`. After apply: 419 rows loaded as `alpha one`
ended as `gamma one` (and E1's ID: a wrong entity, the precision rule P3). `write_history` holds only the first hop for them
(`ON CONFLICT DO NOTHING`), so undo skips them: `batch 1 undone, 3581 rows put back, rows skipped: 2000`; table hash differs from before apply.
Cause: `pg.py::update_statement` writes a new tuple version, which can land in a later block range; a later chunk matches it by its
new value (`m.raw_value = t.col`) and replaces it again. The same happens in a second apply with no mapping change (apply is not idempotent for chains).
Precondition: a name written in place equals an exact spelling of another entity (a homonym of a canonical name). Rare, but the result is a silent wrong ID.
Fix: `pg.py::with_names` must drop (keep the value, write only the ID) every key whose name equals the `raw_value` of another key with a different result in the same
context, or the update must exclude rows written in this batch (match on the `write_history` key set).

### RT-4 (S10, LOW, plan wording): hand-changed ID after in-place

Probe: apply in place, set `skills_std_id = 999` on rows whose value is still the written name, undo. Result: `3 hand-set IDs, 0 survive`, `12 rows put back, rows skipped: 0`.
The plan text for in-place undo compares only the bound column (`WHERE <row_key> AND "<col>" = new_value`), so this follows the plan; the ID and status columns are the app's own.
Marked LIMIT; for the id_status batch the same hand change is skipped and counted (`keys_statement`, checked by the S10 contract tests).

### RT-5 (S10, MEDIUM): ClickHouse undo takes no lock

Probe: after a ClickHouse apply, another session holds `pg_try_advisory_lock(0x57424B, binding_id)`; `std writeback undo` still ran: `C1 ... exit 0`.
`undo.py::undo_pg` takes the lock, `undo.py::undo_ch` does not (`ch.refresh` does). An undo during a running apply rebuilds
`map_<b>_new` at the same time; the later writer wins and a `done` newer batch can be overwritten. Fix: `undo.py::undo_ch` takes the
same lock (`pg.LOCK_SQL`) before `ch.rebuild_map`; best in `undo.undo` once for both branches.

### RT-6 (S10, MEDIUM, known limit)

Probe (6000 rows): apply A, remap, apply B, undo A (`3037 rows put back, rows skipped: 2913`), undo B (`2913 rows put back`).
Result: 2913 rows still hold a value after both batches are `undone`; the table hash is not the one before A.
How bad: only the PostgreSQL path, only when the older batch is undone first, and only for rows that B changed; the plan test T02 allows that order.
ClickHouse is safe (a newer `done` batch refuses the undo; probe C2 passed: exit non-zero, map and statuses unchanged).
Fix if wanted: `undo.py::undo`, refuse a PostgreSQL undo of batch B while an older batch of the binding is `undone` and B's `old_entity` came from it, or compute the old value from the chain of `done` batches only.

### RT-7 (S10, LOW)

`undo.py::undo_pg` returns `skipped + history_rows - restored_rows`: history rows already restored by an interrupted run or never applied
(crash between the history commit and the UPDATE) are reported as skipped. Data is not affected; the reported number is too high.

### RT-8 (S11, LOW, OWNER)

`pg.py::write_back` takes `in_place` from the open batch (`kind`), not from the current action. If the owner turns in-place off after a crash, the resumed batch still writes names.
Decision for the owner: keep (the batch was confirmed when it started) or refuse a resume when `case.in_place` differs. Not probed (code reading only).

## Attacks and results

| Attack | Result |
|---|---|
| Two `apply` at once (30,000 rows, `--chunk-rows 300`) | PASS: one exits 1 `another std writeback apply is running`, the other finishes; table equals the oracle. |
| Mode R: undo and apply after `write_mode = 'R'` | PASS: both exit non-zero, table hash unchanged. `undo` goes through `ddl.load`, which runs `require_write_mode`. |
| Undo without a terminal or with a forged actor | PASS by reading: `undo.undo` calls `vocab.require_owner` first (`--actor-type human` and a tty on stdin and stdout), then a typed confirmation. A free-text `--actor` name is accepted by design, as for every owner command. |
| ClickHouse undo of an older batch when a newer `done` batch exists | PASS (C2): refused, exit non-zero, map content and both batch statuses unchanged. |
| ClickHouse undo after predecessor undone | Not reachable: the newer-batch rule forces newest first. |
| Resume with different chunk ranges | PASS by reading: the plan (`blocks`, `per_chunk`, `total`) and the mapping are read back from the event and `write_history_key`. |
| NULL cell values | PASS by reading: `m.raw_value = t.col::text` never matches NULL, the row keeps NULL (S11 `nulls` are covered by the contract tests). |
| SQL by concatenation, forbidden words in `src/standard/writeback/` | PASS: no f-string builds SQL; all identifiers go through `pg_ident` / `sql.Identifier` / `ch_ident`; `grep` for CREATE TABLE AS, VACUUM FULL, CLUSTER, pg_repack, SET DATA TYPE, TRUNCATE: no hit. `context_expression` places the stored binding context expressions with `sql.SQL` (owner-confirmed, comment `ponytail:` in the code). |
| ClickHouse failed dictionary reload leaves the old map and exits non-zero; exchange back | Not re-run by me (the locked contract test T03 covers it); `ch.rebuild_map` reads: exchange back, reload, drop `_new`, re-raise `WritebackError`. |

## Not attacked

- Hostile identifiers (quotes, Unicode, 52/63-byte names) as table or column names: the worlds fix `public.t` and `skills`; the code uses quoted identifier helpers throughout. DEFERRED to the red team of the identifier step (RT-SQLI-01) with the generator; exact command: `std-server run 'cd ~/std-run/standard-b && uv run pytest -q -p no:randomly tests/contract/p1_s09 -k hostile'` (no such test exists yet).
- Crash by SIGKILL at random chunks (RT-DATA-04) and a crash between history commit and UPDATE with a live hand edit in between.
- The ClickHouse apply with REVOKE, exchange-back and ALIAS ambiguity beyond the locked tests.
- `scripts/verify.sh`, the mutation gate (the lead said never to run them).

Counts: 5 FAIL (RT-1, RT-2, RT-3, RT-5, RT-7), 2 LIMIT (RT-4, RT-6 known limit), 1 OWNER (RT-8), 4 PASS and 1 DEFERRED in the attack table.

---

# Round 2 (re-check of the fixes RT-1, RT-2, RT-3, RT-5, RT-6, RT-7), 2026-11-14

Branch `impl/phases-0-3`, server clone B at `29d07df`. Own probes (`rt2_probes/`, not the regression tests), run on throwaway `std.test=1`
databases of the test containers (testcontainers; none left behind); raw `PROBE` lines in `rt2_probes/raw/b-rt2-N.probe.txt`, server logs
`~/std-run/b-rt2-4..8.log`. Every number is from my own SQL in the probes (table rows, `pg_locks`, `work.write_batch`). RT-4 and RT-8 are owner
questions and are not re-tested (carried over unchanged). The lead's full run (560 passed) was not repeated.

## Verdict: FAIL (two new findings, RT-9 and RT-10; all six fixed findings hold on their own reproductions)

| Finding | Round 2 | Probe and measured result |
|---|---|---|
| RT-1 | PASS | `probe_rt1.py`: 7 odd cells in one apply (all parts unmapped, mapped + unmapped, unmapped first, same unmapped part twice, part with only a closed mapping, `[]`, unclear cell with an unmapped part): exit 0, `[None, None]/{needs_review,needs_review}`, `[20004, None]/{resolved,needs_review}`, `[None, 20004]/...`, closed mapping not used (`[None]`), `[]` gives `{}`/`{}`. A mapping that arrives later is written by apply 2 (`[88, None]`); undo of batch 2 then batch 1 gives the table hash back. |
| RT-2 | PASS (original repro) + NEW RT-9 | Row key `[id, skills]`, `[skills, id]`, `[skills]`: `actions confirm --in-place` exit 1 `bound_column_in_row_key ... Fix:`; with `in_place_correction=true` set by hand in stdwork, `apply` exit 1 with a fix text, 0 batches, table hash unchanged (all three). Defence in depth gap: RT-9. |
| RT-3 | PASS for the apply (wrong IDs 0) + NEW RT-10 (undo) | `probe_rt2_rt3.py`, 300 rows per spelling, `--chunk-rows 300`: chain of 3 (alpha->beta->gamma->delta), cycle (alpha<->beta), name equal to a `needs_review` spelling, name equal to a `related` spelling of another entity: after apply 1 and after apply 2 wrong IDs 0, apply 2 idempotent (hash equal), undo of batch 1 exit 0 and the table hash equals the one before apply. Same-entity spelling (name `ALPHA ONE` = second spelling of the same entity, and the `related` same-entity variant): apply fine (wrong IDs 0, idempotent) but the undo does not restore: RT-10. |
| RT-5 | PASS | Real races, not a hand-held lock (`probe_rt5_rt7.py`, 40,000 rows, `--chunk-rows 100`): (a) apply B running (`pg_locks` shows the advisory lock), undo of A: exit 1 `another std writeback command is running ... Fix:`, A still `done`, no undo batch, B finishes and every row equals B's mapping (0 differing); (b) undo of B running, apply started: apply exit 1 `another std writeback apply is running`, 2 apply batches, table equals the state after A; (c) two undos of A at once: exit codes `[0, 1]`, 2 undo batches in total. ClickHouse: lock held, undo exit 1 `another ... Fix:`, map content and rows unchanged; after the lock is released the undo works (exit 0). |
| RT-6 | PASS | 19 sequences (`probe_rt6.py`; 12 PostgreSQL id_status, 7 in-place with some entities that have no unique name, and rows inserted between the batches): every order of 3 applies and their undos, e.g. `A B u1 u2`, `A B u2 u1`, `A B C u2 u3 u1`, `A B u1 C u3 u2`, `A B C u1 u2 u3`, `A u1 B C u2 u3`, `A B u2 a u1 u3`. After every undo: (i) a row-level model (a row holds what the latest `done` batch that wrote it wrote) is compared, (ii) WRONG-ID check: no row holds an ID that no `done` batch maps its loaded value to. 33 undos ran: 0 wrong-ID rows, the reported skipped count equals my own count in every one (e.g. `A B u1 u2`: reported `753 put back, 735 skipped`, model 735). 16 undos were refused, each with the table unchanged and the batch still `done`. `A B u1 u2`: the undo of B is refused (exit 1); in-place the same (exit 1, state unchanged). Note below (not a wrong value). |
| RT-7 | PASS | In place (`probe_rt5_rt7.py`): 50 rows already put back by hand (an interrupted undo), 7 hand-edited, 4 deleted, 2 reset to the old value by hand with the written ID kept: reported `419 rows put back, rows skipped: 11` = 7 + 4 by my count, 0 written names left, the 2 hand-reset rows lost the written ID. id_status: 100 already put back, 11 hand-changed to ID 123456789: `5841 rows put back, rows skipped: 11`. |

Carried over, not re-tested: RT-4 (LIMIT, plan wording), RT-8 (OWNER).

## New findings

| # | Source | Severity | Status | Finding |
|---|---|---|---|---|
| RT-9 | RT-2 route | MEDIUM | FAIL | The row key changes after an in-place apply (a DBA re-keys the table, the profile stores the new `row_key`): the undo marks the batch `undone`, restores only the rows that need no history, and 60 of 120 rows keep the written name. |
| RT-10 | RT-3 route | HIGH | FAIL | In-place with a name that is another raw spelling of the same entity (the canonical casing, e.g. `Python` for `python` and `Python`): the undo of a multi-chunk table exits 0 and `undone`, but 173 of 300 rows still hold the name. |
| RT-11 | RT-7 route | LOW | LIMIT | A rerun of an undo whose first run finished the rows but crashed before the bookkeeping is refused when the first run had skipped rows. |
| RT-12 | RT-1 route | LOW | LIMIT | A raw cell that names a part value ID with no `observed_value` row still crashes `apply` with `KeyError: 987654`. |
| RT-13 | RT-3 route | LOW | LIMIT | A mapping added after the apply for a spelling that equals a written name (a homonym) rewrites the rows the first apply wrote. |

### RT-9 (MEDIUM)

Reproduction (`probe_rt2_rt3.py::test_rt2_key_changes_after_apply`): in-place world, 120 rows, 3 keys with kept values; apply; then
`UPDATE work.source_binding SET row_key = '{id,note}'` (what a profile re-run after a re-keying stores; emulated by SQL, not by a real re-profile);
`std writeback undo`. Output: `batch 1 undone, 60 rows put back, rows skipped: 60`; batch statuses `['undone', 'done']`; 60 rows still hold `canon a`;
table hash differs from before the apply.
Cause: `undo.py::rows_statement` builds the key with the current `row_key` (`pg.py::row_key_expression`), the history holds the old shape; no replaced row
matches. The RT-2 guard `restored + restored_rows == 0 and skipped` does not fire because the 60 kept rows (no unique name) are put back by `keys_statement`.
The count is honest (60 skipped) but the batch cannot be retried. Fix: compare the key names of `write_history.row_key` with the binding's `row_key` and refuse
with a fix text, or refuse an `undone` when `history_rows - restored_rows - held_old` is more than the rows changed since (count by value).

### RT-10 (HIGH)

Reproduction (`probe_rt2_rt3.py::test_rt10_same_entity_name_undo`, `std.test=1` databases): one entity with the only name `ALPHA ONE`, one unit with the raw
spellings `alpha one` and `ALPHA ONE` (exact), 300 rows each, in place. Apply is correct (0 rows keep `alpha one`, all hold the name, ID set; the RT-3 rule lets
this through because both keys have the same ID and status). Undo, 18 blocks, `--chunk-rows 300`:
`batch 1 undone, 727 rows put back, rows skipped: 173`; after: `alpha one` 127 rows (loaded 300), `ALPHA ONE` 473 (loaded 300); batch `undone`; table hash differs.
With `--chunk-rows 100000` (one chunk, 30 blocks) the same undo gives `900 rows put back, rows skipped: 0` and the hash equals the one before the apply.
Cause (hypothesis, consistent with the one-chunk pass; I did not trace ctids): a replaced row holds `ALPHA ONE`, which is also a raw spelling of a key with the batch's new
ID; `undo.py::keys_statement` and `undo.py::rows_statement` both act on it in the same chunk, the first UPDATE moves the tuple outside the block range of the chunk
(or behind it), and the second statement or a later chunk never meets it. Reached by a normal case (the entity's canonical casing is also a spelling in the data);
not hostile. The skipped count is reported, but the batch is `undone` and a retry is refused (`put back no row` is not raised as 727 were put back).
Fix: `undo.py`, for an in-place batch make `keys_statement` skip rows that have a `write_history` row (exclude by the row key), or run `rows_statement` first and
loop until no row of the history is left in the table.

### RT-11, RT-12, RT-13 (LIMIT)

- RT-11: `probe_rt5_rt7.py::test_rt7_inplace_counts`: after an undo that skipped 11 rows, the batch status was set back to `done` by SQL (a crash between the last
  chunk and the bookkeeping transaction); the rerun: `error: the undo of batch 1 put back no row and skipped 11, so the batch stays done`. Everything restorable
  was restored; the batch stays `done`, so the next apply takes it as the previous `done` batch. Narrow window, needs a crash and a hand-changed row.
- RT-12: `probe_rt1.py::test_rt1_dangling_part`: `part_value_ids = {987654}` with no `observed_value`: apply exit 1 `KeyError: 987654` (no fix text). Not checked
  whether the match pipeline can leave such a cell (the array has no foreign key); RT-1 itself (observed value without mapping) is fixed.
- RT-13: `probe_rt2_rt3.py::test_rt3_collisions[late_mapping_of_the_name]`: unit `alpha one` -> E0 named `beta one`; the spelling `beta one` has no mapping at apply 1
  (one loaded row). A mapping `beta one` -> E1 arrives; apply 2 rewrites the 300 rows apply 1 wrote to E1's name and ID (`now ('gamma one', 77, 'resolved')`, want 76),
  the undo of batch 1 is refused (`put back no row`). The stateless RT-3 rule sees only keys that have a mapping. Needs a homonym (the text is the canonical name of E0
  and an exact spelling of E1).

## Note on RT-6 (not a wrong value, for the lead)

`A B u1 C u3` (PostgreSQL): after `u3` (undo of C, applied after A was undone while B was `done`) the table equals B's table exactly (0 rows differ from the latest
`done` batch), but 794 rows differ from the table before C was applied: C's `old_entity` for a key comes from the previous `done` batch (B), not from the row, so rows
that A had written and `u1` had put back to NULL get B's key value again. Every value is one a `done` batch maps its raw value to (the WRONG-ID check), so I count it as
the key-level history working as the plan says, not as a failure. In place the same (`A B u1 C u3 u2`, 540 rows).

## Not run

- Mode D variants of the races and of RT-9/RT-10 (only mode W worlds), a real kill (SIGKILL) of an undo mid-run (RT-11 is emulated by SQL), a real profile re-run for RT-9.
- `scripts/verify.sh`, the mutation gate, tests/contract/p1_s05 (the lead said never).

Counts (Round 2): 6 PASS (RT-1, RT-2 original, RT-3 apply, RT-5, RT-6, RT-7), 2 new FAIL (RT-9, RT-10), 3 new LIMIT (RT-11, RT-12, RT-13), 2 OWNER carried (RT-4 as LIMIT, RT-8), 0 deferred.

# Round 3 (completion of the Round-3 WIP: the RT-6 and RT-7 rows, new probes on the fixed regions, the closable LIMIT rows), 2026-12-08

## Round 3 (completion; the WIP section above stays verbatim as the pre-completion baseline)

Code under test: HEAD 714a45f (fixes 81b573b, 614dd32), checked out by bundle into a new git worktree `~/std-run/rt3-wt` on the server (clone B holds the
implementer's uncommitted copy of the same fix, so it was not touched). Probe: `evidence/P1-S09/redteam/probe_r3.py` (uses `rt2_probes/probe_rt2_rt3.py::late_mapping`).
Run under `flock /tmp/std-heavy-2.lock`, `uv run pytest -q -p no:randomly --runxfail -s`; raw `PROBE` lines in `redteam/raw/b-rt3-1.probe.txt` (18 passed) and
`redteam/raw/b-rt3-2.probe.txt` (19 passed). The chunk size of an undo is the one of the apply batch (`write_batch.chunk_rows`), so "chunk" below is the apply's `--chunk-rows`.
No `std.test=1` container is left. The lead's full run (562 passed) was not repeated. Every number is from my own SQL (table hash and rows of `public.t`, `work.write_batch`, `work.write_history`).

| Finding | Round 3 | Probe and measured result |
|---|---|---|
| RT-10 | PASS | Collisions x chunk sizes 1, 7, 300, 100000 (1 and 7 give one block per chunk: 14 to 21 chunks; 14 to 36 blocks, 800 to 1200 rows): same entity, name `ALPHA ONE` = spelling (same1); same entity, 3 spellings, name `Alpha One` (same3); chain alpha->beta->gamma->delta (chain3); each 4 chunk sizes. Cycle, name = `related` spelling of another entity, name = `needs_review` spelling: chunks 7 and 300. All 18: undo exit 0, `batch 1 undone, N rows put back, rows skipped: 0`, 0 rows differ from before the apply, statuses `['undone','done']`. Two batches: batch 1 collision, spelling `alfa one` mapped late, batch 2 writes it (chunks 7, 300): `u2 u1` exit `[0,0]`, 0 rows differ from the loaded table, hash restored; `u1 u2`: u1 exit 0, u2 refused exit 1 (RT-6 rule, `batch 1 ... was undone while batch 2 was done ... Fix:`), batch 2 stays `done`, 200 rows keep batch 2's names (expected under that rule, not a wrong value). |
| RT-9 | PASS (one LIMIT) | In-place apply (1000 rows, chunks 7 and 100000), then `source_binding.row_key` set to `[id,note]`, `[note]`, `[note,id]`, `[skills]`: `write_history.row_key` names `['id']`; undo exit 0, 1000 rows put back, 0 skipped, 0 rows still holding the written name, table hash equals the one before the apply (all 8). Reverse direction (apply with key `[id,note]` or `[note,id]`, binding key back to `[id]`): history names `['id','note']`, same result (4 runs). LIMIT as the implementer says: key column `id` renamed after the apply: undo exit 1, batch stays `done`, table unchanged, the message is a raw SQL error (caret line) with no Fix text; accidental trigger is a DBA rename, the refusal is safe, so LIMIT (J11). |
| New refusal "rows left holding the written name" | PASS (not fired wrongly) | Legitimate in-place undos (layouts same1 and same3, 800 and 1200 rows, chunk 7): 7 rows hand-changed, 4 deleted, 3 reset to the old value by hand (ID kept), 5 changed away and back to the written name, 20 new app rows (10 with the written name, 10 with the old spelling, no ID). Undo exit 0, `789 rows put back, rows skipped: 11` (same1), `1189 ... skipped: 11` (same3); 11 = 7 + 4 by my count; 0 history rows still hold the written name; table hash after the undo does not change by a second undo: second undo exit 1 `... is in_place / undone, so it cannot be undone. Fix:`, batch statuses unchanged `['undone','done']`. Not triggered wrongly in any of the 37 probe runs. |
| RT-6 | NOT RUN | Next command (server): `cd ~/std-run/rt3-wt && flock /tmp/std-heavy-2.lock env PATH=$HOME/.local/bin:$PATH uv run pytest -q -p no:randomly --runxfail -s tests/probe_rt3/test_probe_rt6.py -k "u1 and (test_rt6_pg or test_rt6_inplace)"`. Only indirect evidence: the `u1 u2` refusal above shows the RT-6 rule still fires in place. |
| RT-7 | NOT RUN (partial) | Next command: same line with `tests/probe_rt3/test_probe_rt5_rt7.py -k test_rt7_inplace_counts`. Indirect: the hand-changed (7) plus deleted (4) rows gave `rows skipped: 11` in both refusal runs above (exact by my count), 0 written names left. |

Carried over, not re-tested: RT-4 (LIMIT), RT-8 (OWNER), RT-11, RT-12, RT-13 (LIMIT).

Round 3 counts: RT-10 PASS, RT-9 PASS (1 LIMIT: renamed key column, no Fix text), new refusal PASS, RT-6 and RT-7 NOT RUN, 0 FAIL, 0 deferred.
Not run: bigger tables (largest 36 blocks), a real kill (SIGKILL) of an undo, ClickHouse, mode D, a real profile re-run for RT-9; a concurrent app UPDATE during the undo (a legitimate trigger of the refusal; refusing there is by design).

## Round 3 completion (same day: the RT-6 and RT-7 rows, the crash-resume and context attacks, the closable LIMIT rows)

Code under test: remote tip `2974288` (fixes `81b573b`/`614dd32` inside; includes the sibling TEST P1-S03 assertion fix `daf0f4e` and the remote-only TEST P2-S09 commits — the origin fetch hung all session, so every transfer went by git bundle; guard bases resolved with `git merge-base HEAD 614dd32~1` = `d19f3c0`). Probes: `redteam/probe_r3c.py` (new: RT-6 sequences x collision layouts x crash resume, RT-9 through a real re-key, the double-undo refusal, RT-10's collision with a context binding) and the round-2 probes run unchanged as byte-level re-checks (`test_probe_rt1.py`, `test_probe_rt2_rt3.py`, `test_probe_rt5_rt7.py`, `test_probe_rt6.py` copied into `tests/probe_rt3/`). Logs: `~/std-run/r3c-1..7.log`, `r3rt-1.log` (23 passed, 155 PROBE), `r3rt-2.log`, guard `r3g-1..9.log` — all under `flock /tmp/std-heavy-2.lock`, `uv run --frozen pytest -q -p no:randomly --runxfail -s`. The r3c runs needed five iterations of probe fixes (skipped ops in the sequence, the ids index, the append-only routes: `value_mapping`/`observed_value` moves go through `valid_to` and fresh rows, never DELETE) — every early failure was a probe bug, none a product FAIL.

| Item | Round 3 | Measured result |
|---|---|---|
| RT-6 | PASS | `test_probe_rt6.py` (the round-1 sequences) plus the new collision grid (`probe_r3c.py::test_r3c_refused_undo_then_new_batch`, 3 layouts x 3 orders): every undo either exits 0 or is refused with the RT-6 fix text; `A B u1 u2` gives exits `[0, 1]` in all three layouts (the undo of B refused after A was undone, B stays `done`, no row holds an ID with no value); `A B u1 C u3 u2` gives `[0, 0, 1]` (C applies while B is `done` and A `undone` as batch 4, `u3` undoes C, `u2` refused by the RT-6 rule); zero rows with an ID and no value in all 9. The RT-6 known limit is unchanged by design. |
| RT-7 | PASS | `test_probe_rt5_rt7.py` on the fixes: 155 PROBE lines, 23 passed — the skipped counts equal the model's counts (hand-changed and deleted rows), and the new grid adds the crash-resume route: `STD_TEST_CRASH_AFTER_CHUNK=1` mid-apply, undo of the resumed batch, every layout: exit per the model, no phantom skips (0 failures in 9 crash variants). |
| RT-9 (real re-key) | PASS | `test_r3c_rt9_after_reprofile`: batch written with key `[id]`, binding re-keyed to `[id,note]` after the apply, then undo: exit 0, 500 rows put back, 0 rows still holding the written name, table hash equals the one before the apply (undo uses the key names of the batch, `load_undo` returns them; matches the WIP row above). |
| New refusal (double undo) | PASS | `test_r3c_second_undo_refused`: second undo exit 1 `... is in_place / undone, so it cannot be undone. Fix:`, exactly one undo batch, table hash unchanged by the refusal. |
| New attack: RT-10 collision x context binding | PASS | `test_r3c_same_entity_name_with_context`: the p1_s09 context world (country/domain/city, one entity behind every planted spelling), apply wrote the collision name into all contexted rows, `undo` exit 0, `batch 1 undone, 19800 rows put back, rows skipped: 0`, every country's rows back, hash restored: the keys_statement NOT-history guard and rows_statement cooperate with the binding's context expression (no round-2 grid ran with a context). |
| RT-12 | CLOSED (was LIMIT) | `test_probe_rt1.py::test_rt1_dangling_part` now refuses at the plant itself: `raw_cell: part_value_ids contains nonexistent observed_value 987654` (`work.raw_cell_parts_exist()` trigger) — a targeted message, not the round-2 raw `KeyError: 987654`. |
| RT-13 | LIMIT (re-measured) | `RT3 late_mapping_of_the_name`: apply 1 wrong IDs 0; a `beta one` -> E1 mapping arriving after the apply makes apply 2 rewrite the 300 rows apply 1 wrote (`('gamma one', 21, 'resolved')`, want 20), undo of batch 1 refused (`put back no row and skipped 300 ... Fix:`). Unchanged behavior, still needs a homonym; carried. |
| RT-11 | LIMIT (unchanged, read) | The crash window stays bookkeeping-only: `undo_pg` runs its chunks and the bookkeeping in one transaction and `CRASH_ENV` is read by `write_back` only, so the emulated rerun-after-crash of round 2 is unreachable through a seam; the SQL-emulated refusal of round 2 stands. |

Carried: RT-4 (LIMIT, plan wording), RT-8 (OWNER), RT-9's renamed-key-column LIMIT (J11), RT-13, RT-11.

Round 3 counts (completion): RT-6 PASS, RT-7 PASS, RT-9 real re-key PASS, double-undo PASS, context attack PASS, RT-12 CLOSED, RT-13 LIMIT re-measured, 0 FAIL, 0 deferred; combined with the WIP rows: 7 PASS, 1 CLOSED, 2 LIMIT, 0 FAIL. Guard: `run_all.sh --cloud d19f3c0` 8/8 pass, exit 0 (`r3g-9.log`; earlier runs' fails were a sibling's unfixed p1_s03 redteam2 assertions, fixed on the branch by `daf0f4e`, and the probe dir in the work tree). Remote server disk end: 54G free (6% used), 0 containers left behind.

Lead re-check 2026-12-08: `probe_r3c.py` re-run locally by lead from a scratch copy at tip 0a960db — 21 passed in 138 s (crash grid included), log `~/std-logs/p1s09-r3c-lead-recheck.log`; the crash-resume row is therefore confirmed on this machine, not only the run host.
