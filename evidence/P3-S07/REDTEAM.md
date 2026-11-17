# P3-S07 red team, round 1

Head tested: 00de45f (server clone B; the S07 sources `writeback/`, `entities/pit.py`, `review/queue.py`, `release/apply.py`, migration 0016 are unchanged since
6bfa97d; later commits only touch S06 and `merge.py::check_pending`). Contract run at 6a81d75.
Code lookup: graphs not used (diff of 6bfa97d read directly, `pg.py::write_back` and `ddl.py::apply` read for the flow).
Raw outputs: `redteam/contract-run.log`, `redteam/probe-out.log` (every `RT` line below, three server runs), `redteam/lint-mypy.log`. Probe source
`redteam/rt_probe_s07.py.txt` (copied to `tests/contract/p3_s07/` on the server for the run only, removed after; not in the repo's tests).
Own SQL on `work.*`, `ref.*` and the source tables throughout. `verify.sh` was not run (the lead named the contract run and probes; the full suite is hours): ruff,
ruff format, the eight guards pass; `mypy --strict src/` has 2 errors, both older than this step (`argilla` extra not installed locally, `pg.py:267` from 9cb77aa1).
Totals: 18 pass, 4 fail (F1, F2 high; F3, F4 medium), 2 limit, 1 owner (row 25; the owner items at the end are not counted), 0 deferred, 1 not run (row 17). Minor items (F5 to F9) are listed under the findings, not counted.

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | Re-run `tests/contract/p3_s07` on the server | PASS | `7 passed in 70.30s` (T01 to T05, PostgreSQL and ClickHouse, Argilla ran). No skip, xfail or hidden skip; expected values come from the plan and the planted input. |
| 2 | Hook `entity merge` (own SQL, mode D) | PASS | A01: merge A->B, `1 mappings moved`, source rows `{1..3: (B,'resolved')}`, `n_tup_upd` delta 2 (only A's 2 rows), one `writeback.apply` event `7000007` with payload `trigger: 7000006` (the merge event) and `binding: 1`. Chain B->C (A04): rows 1 to 4 show C, one event with trigger 7000009. |
| 3 | Hook `review pull` | PASS | Covered by contract T01 (PostgreSQL and ClickHouse ALIAS), same code path as 2; `queue.py::pull` calls `propagate` before it raises on failed items (read). |
| 4 | Hook `release apply` (accepted impact items) | PASS | H01: the apply that decides 2 items prints `binding 1: nothing written (write mode not confirmed ...): results in stdwork only` for both bindings, no pending row. Only the "nothing written" branch was run (the P3-S04 world has no confirmed write mode); the D/W branch is the same `propagate` call as 2. |
| 5 | Idempotency, only changed rows | PASS | A02: a second `writeback apply --binding` updates 0 rows (`n_tup_upd` delta 0). Merge in A01 updated exactly 2 rows. (Each no-op apply still records an empty batch and a `writeback.apply` event, see F5.) |
| 6 | Mode D, W, R | PASS | D: A. W: B (own container). R: F01, merge with the app user owning the table: `source_counters` equal before and after (`n_tup_ins/upd/del`, columns, rows), 0 write batches, events `writemode.confirm ... entity.merge` and no `writeback.apply`; output says `results in stdwork only`. RT-RULE-06 holds: `propagate` never connects to the source in mode R. |
| 7 | Mode R: stale pending row and `--pending` | PASS | F01: a manual row in `work.writeback_pending` for the mode-R binding is deleted by the merge; F02: `--pending` on a re-planted row prints `nothing written (write mode R...)`, row deleted, counters unchanged. |
| 8 | In-place corrected values follow, with history | PASS | K02 (`inplace` binding, names set to `lang='en'`): after merge A->B rows 1 and 2 changed `'alpha'` -> `'beta'`, `work.write_history` has 2 rows `({'id':1}, old 'alpha', new 'beta')`, `({'id':2}, ...)`, batch kind `in_place`, event trigger 7000004. (The first K run without `lang='en'` showed `inplace_skipped_no_unique_english 2`, the P1-S09 rule, not an S07 fault.) |
| 9 | Source down: mapping change stays, pending row | PASS | B01/B04: source stopped, merge exit 0, mappings `[(alpha, B), (beta, B)]`, redirect kept, `work.writeback_pending` row `(1, since, 'OperationalError: connection failed ... Connection refused')`. FK to `source_binding` and PK block a row for binding 999999 and a duplicate (B07). |
| 10 | Never-recovering binding | PASS | B02: `--pending` while still down exits 1, `since` unchanged (`True`), `reason` replaced, still one row. B06: after restart `--pending` writes (`batch 3 done`), row removed, state `{1..3: (B,'resolved')}`. No password or secret from `.env` or the source appears in reason or output (B03: `[]`). |
| 11 | Two propagates on one binding (concurrency) | **FAIL, high** | F1. |
| 12 | Interrupted batch, then a second mapping change | **FAIL, high** | F2. |
| 13 | Crash mid-chunk in propagate, then `--pending` | **FAIL, medium** | F3. |
| 14 | One `writeback.apply` event per binding, trigger in the payload | PASS | A01, A04, K02: exactly one event per binding per command, `trigger` = the command's event. (A resumed or `--pending` retry has no trigger: F5.) |
| 15 | Hostile identifiers and values | PASS | The diff builds no SQL from names: `propagate` and `pit` take integer IDs and bind values; `trigger` is an int in a JSON payload. A14: value `x'; drop table work.value_mapping; --` is looked up as text (exit 1, table intact, D1 current mappings unchanged); upper-case and padded value normalizes to the same entity. Table, schema and column identifiers are `ddl.py`/`pg.py` code of P1 steps (unchanged by the diff). |
| 16 | Huge value counts | LIMIT | I01: 300,001 fabricated mappings on one entity, merge exit 0 in 9.3 s, child max RSS 298 MB (112 MB before), 300,004 history keys in one batch. Memory grows with the number of distinct values (the whole mapping is built in memory, `pg.py::start_batch`, P1-S09 design): about 0.6 KB per value, so 5 million values is about 3 GB. `of_event` is a scan of `work.value_mapping` (no index on `event_id`; EXPLAIN is a parallel scan), once per merge. ponytail: acceptable below some millions of values. |
| 17 | ClickHouse dictionary reload, partial source failure (two bindings, one down) | NOT RUN | CH is covered by contract T01 and T02 (ALIAS shows the new ID right after the command). Not run: a ClickHouse source that fails during `ch.refresh`, and a command that changes two bindings with one failing (needs a second binding in one world; `propagate` has one try/except per binding, read). |
| 18 | `std entity at` boundaries `valid_from <= D < valid_to` | PASS | A12 at mapping 1: `valid_to` -> mapping 5 (the next), `valid_to` minus 1 microsecond -> mapping 1, `valid_from` -> mapping 1. Same at mapping 5 -> 7. Redirects filter `at <= D`: at `valid_from` of mapping 1 the survivor is A itself, `redirects []`. |
| 19 | PIT date formats and time zones | **FAIL, medium** | F4. `Z`, `+02:00` and `+00:00` give the same answer; `yesterday`, `''`, `2026` exit 2 with the argparse message. |
| 20 | PIT unknown binding or value, odd input | PASS | `999999` and `-1` binding, unknown value, empty value, `--context` of `[]`, `null`, `"x"`, `{"a": 1}` (wrong context): exit 1 with the "Fix:" message. `{bad`: exit 2. No `--binding`, `--value` or `--date`: exit 2 `needs --x`. Date before the first mapping and a NULL-entity value: exit 0 with `mapping null`, `events []` (A11) and `state 'unresolved', entity null` (A16). |
| 21 | PIT merged entities, redirect chain | PASS | A13 after A->B->C: `mapping` is the `propagation` row on C, `as_written` 5000001 (A), `survivor` 5000003, `redirects` lists both hops with their events, `events` includes both merge events. A12 at mapping 5's `valid_from` (after the 1st merge, before the 2nd): `survivor` B, `redirects` `[B]`. |
| 22 | PIT JSON and events listed | PASS | Valid JSON with `binding_id, value, date, mapping, entity{as_written, survivor, redirects}, names, events`; each answer lists the events of its mapping and redirects. |
| 23 | Migration 0016: grants, idempotency, constraints | PASS | G01: `std_app` has `DELETE, INSERT, SELECT, UPDATE` (what the code uses), `std_admin` all; PK `binding_id`, FK to `source_binding`, `since` default now(), `reason NOT NULL`. G02: `std db migrate` twice: `0 applied` both times. (No `CHECK (reason <> '')`: the code never writes an empty reason, low.) |
| 24 | Unapplied events (check_pending) and atomicity of the work side | LIMIT | `entity_command` merge: `check_pending` (now incl. splits, 00de45f) runs before the event; `propagate` runs only after `apply_until_done` succeeded and after the applier lock is released (a second owner command can run in between, which is why F1 exists). The crash window of P3-S05/S06 (stdref committed, work step not run): `std events apply` later moves the mappings but nothing propagates and no pending row exists: part of F3. |
| 25 | Tests: strength, hidden skips, edits | PASS / OWNER | No skip or `assert True`; T04 asserts only presence of IDs (key-agnostic by design): a mutant that returns the survivor as "as written" still passes t2+ (progress.md item 4, OWNER below). `tests/unit/test_cli.py` change (`entity at` -> `ops orphan-check` as the unbuilt command) keeps the assertion. `MUTATE.txt` lists no module, so neither module has mutation coverage (owner, as P3-S05/S06). |
| 26 | RT-ALL-04, 05, 06 on the diff | PASS | One broad `except Exception` in `propagate.py`, with a `ponytail:` comment, it records the failure in `writeback_pending` and prints it; no `.pth`, hook, plugin, config or build change; no `.env` value in logs or evidence (B03, `check_no_secrets` pass). |

## Findings

### F1 (high): a successful propagate deletes the pending row of a concurrent failed one, the source stays stale

`propagate.py::propagate` takes no lock of its own; `pg.write_back` holds `pg_try_advisory_lock` per binding and a second apply fails at once with `another std
writeback apply is running`. `propagate` turns that failure into a pending row, and the first run then ends with `CLEAR_SQL`. The first run wrote the mapping it
read before the second change, so the row that said "write again" is gone. Realistic: the owner's daily `--pending` cron, a `review pull` and a merge on one
binding; the window is as long as the write-back (hours on a large table); `propagate` also runs after the applier lock is released.
Reproduced (probe D, mode D, source table locked in SHARE mode so the first UPDATE waits): M1 merges A->B (write-back waits), M2 merges C->D:

```
D02 M2 (C->D) exit 0 | ... binding 1: write-back failed and is kept in work.writeback_pending ... Detail: WritebackError: another `std writeback apply` is running for binding 1.
D02 pending after M2 [(1, ..., 'WritebackError: another `std writeback apply` is running for binding 1. ...')]
D03 M1 exit 0 | ... binding 1: batch 2 done, 1 chunks, 2 rows updated in this run
D03 pending after M1 finished []
D03 current mappings [(a1, 5000002), (b1, 5000002), (c1, 5000004), (d1, 5000004)]
D03 source state {1..3: (5000002), 4: (5000003), 5: (5000003), 6: (5000004)}     <- c1 rows 4 and 5 show C, the mapping says D
D04 --pending afterwards: no binding is waiting for write-back
```

Why it matters: silent wrong IDs in the source database with nothing in `writeback_pending`, the table that is the only retry path (D18). The same happens if M1 is the cron's `--pending`.

### F2 (high): a resumed open batch writes the old snapshot, propagate reports success and clears the pending row

`pg.write_back` resumes any `running` or `waiting_vacuum` batch of the binding (`OPEN_BATCH_SQL`) and writes the mapping that batch stored when it started
(`load_map`); it never looks at mapping changes made since. `propagate` calls it for a newer change, gets a success line and deletes the pending row. An open batch is
what a crash, a lost connection mid-chunk or `WaitingVacuum` (mode D, the usual case on a large table: the code raises, `propagate` stores the failure and the batch stays
`waiting_vacuum`) leaves behind. Reproduced (probe C, 15,000-row table, merge A->B crashed after chunk 1 of 2 with `STD_TEST_CRASH_AFTER_CHUNK=1`, then merge B->C):

```
C01 batches [(1,'done',2,2), (2,'running',1,2)]     rows still showing A 2226, rows showing B 7770
C02b second merge B->C: ... binding 1: batch 2 done, 2 chunks, 2226 rows updated in this run     <- batch 2 = the A->B snapshot resumed
C02b current mappings by entity [(5000003, 3)]         <- all three values map to C
C02b source rows by id {A: 0, B: 9996, C: 4998}        <- 9,996 rows show B, not C
C02b pending []
C03 manual apply: batch 3 done, 2 chunks, 9996 rows updated   (only a manual run fixes it)
```

### F3 (medium): a crash or kill during propagate leaves no pending row

The pending row is written only in the `except` of a surviving process, after the mapping commit. SIGKILL, OOM, power loss, Ctrl-C or an unexpected failure outside `propagate`
(for example an exception between the per-item commits of `review pull` and its final `propagate`, or a crash in the window between the stdref commit and the work step
of a merge followed by `std events apply`) leave mappings that differ from the source and no row for `--pending`. Reproduced: C01 `merge exit 70` (crash after chunk 1),
`pending rows []`, `C02 --pending: no binding is waiting for write-back`, 2,226 rows still show A. Fix direction (not a patch): record the pending row in the transaction
that changes the mappings (or before `ddl.apply`) and delete it after success.

### F4 (medium): `std entity at --date` with a date or timestamp without an offset crashes with a traceback

`cli.py` advertises `--date` as "ISO 8601 date or timestamp"; `pit.at` compares `when < m["valid_to"]` in Python, naive against `timestamptz`. Any closed mapping row at or before D
raises `TypeError`, exit 1, uncaught. The contract test passes an offset only.

```
A11 naive-ts '2026-11-17T21:43:42.842102' exit 1 | ... when < m["valid_to"]] ... TypeError: can't compare offset-naive and offset-aware datetimes
J01 date-only tomorrow 2026-11-18 exit 1 | ... TypeError: can't compare offset-naive and offset-aware datetimes
J01 date-only today 2026-11-17 exit 0 | "mapping": null, "as_written": null   (no mapping row starts before midnight, so nothing was compared)
```

### Minor (not counted)

- F5 (low): a write by `--pending` (or any call with `trigger=None`) has no `trigger` key in the event (B06: events 7000005 and 7000006 without it), so the retry after a failure, the path T03 describes, is not linked to the change. A plain `writeback apply --binding` does not delete the pending row (B05); the next `--pending` then writes an empty batch and event (`batch 3 done, 0 rows`).
- F6 (low, owner): a command whose write-back failed still exits 0 (B01 merge exit 0; `review pull` ignores `propagate`'s failure count). The failure is printed and in `writeback_pending`, but a script cannot see it. The plan names no exit code.
- F7 (low): `std writeback apply --pending --binding N` ignores `--binding` and retries every pending binding (A03: exit 0, `no binding is waiting`).
- F8 (low, owner): `entity split` and `release apply` safe changes (name or status changes of entities) do not propagate; after a split the source rows still show A as `resolved` until a `review pull` (plan text: "entity split reviews"). Name changes of in-place bindings from safe changes wait for the next write-back.
- F9 (low): `entity at` prints `date` as ISO (`T`) and the other times with `str()` (`2026-11-17 21:43:42.67+00:00`); the plan names no format.

## Owner items (not counted)

1. When the source is read: the tests and the code read it when the command ends (T01 "no extra command"); the plan says "ends by calling `propagate`". Confirmed true by A01, but the written-back state is reached only after F1 and F2 are fixed.
2. JSON keys of `entity at` (`mapping`, `entity.as_written`, `entity.survivor`, `entity.redirects`, `names`, `events`): the plan names none.
3. T04 reading: `as_written` = the latest non-`propagation` mapping row at D, so at t2+ both E2 and E3 appear (A13: `as_written` 5000001, `survivor` 5000003, `mapping` on 5000003). For a value after a split the mapping is `needs_review` but `as_written` is still A. The plan says "E2 written, survivor E3": matches the plan sentence, not stated for splits. The test cannot tell `as_written` from `survivor`.
4. Plan migration number 0011 vs the implemented 0016 (0011 is `0011_ai.sql`); `docs/implementation/40-phase-3.md` still says 0011. The migration changes the refdb cache key (a first run built a new volume; disk stayed above 50 GB free).
5. Exit code when write-back fails (F6) and propagation of `entity split` itself (F8).
