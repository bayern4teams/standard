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
