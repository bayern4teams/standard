# P1-S11 progress

## Test writer

### STATE (finished, 2026-11-13)

- Done: tests, `P1-S11` in `tests/pending.txt`, ruff clean. Probe `b-s11-probe-3.log`: `1 passed` (helpers fine; probe 1 and 2 failed on a probe typo, zip of 12 bases with 10 ids, fixed). Run `b-s11-test-2.log` at 5fa424a: `9 failed in 35.97s`. `TESTS_FAIL.md` written. Graphs not used: the tests import nothing from `standard.*`.
- Next: nothing for the test writer; the implementer starts from `TESTS_FAIL.md`.

### Choices (taken so far)

1. Column `skills` of `public.t (id bigint PK, skills, note)`; mode W (admin) except one mode D extra; stdwork and stdref names planted by SQL.
2. History rows must live in `kind = 'in_place'`, `done` batches; row key is `{"id": n}`.
3. `inplace_skipped_no_unique_english` is looked up in any `writeback.apply` event payload (nested), else in the printed output.
4. T04 generator leaves out sets where a rule with 2 names is followed by a rule with exactly 1 (plan reads both ways).
5. T05: apply refuses (non-zero, #128 message) when the stored action says in-place on a table with no row key (stdwork row edited by SQL), because the confirm refusal already passes today (L3).

### Open questions for the lead

1. The tie reading of choice 4. 2. Where the skipped count is reported (choice 3). 3. T05 needs an apply-time guard (choice 5); alternative: accept T05 as regression only.

## Implementer

### STATE (2026-11-13)

- Done: `writeback/inplace_name.py` (pure rules), extension of `writeback/pg.py` (names fixed with the batch, history before UPDATE in one source transaction, one UPDATE sets ID, status and the bound column), apply-time refusal in `writeback/ddl.py`, unit tests `tests/unit/test_writeback_inplace_name.py`. Local ruff, mypy and unit tests pass. Graphs: not used (the code is small and known; files read directly).
- Server runs at 86202ef: `b-s11-impl-1.log` (`tests/contract/p1_s11 tests/unit --runxfail`) `491 passed in 111.12s`; `b-s11-impl-2.log` (p1_s09, p1_s04, regression p1_s04) `33 passed in 174.97s`.
- After the `check_sql_building` fix (3 literal-SQL changes in pg.py), at the final commit: `b-s11-impl-3.log` (p1_s11 --runxfail, p1_s09, p1_s04, regression p1_s04, tests/unit) `524 passed in 285.54s`. Guards all pass.
- Next: nothing for the implementer; mutation gate and red team are the lead's.

### Choices

1. No migration: the name of a key lives in `write_history_key.new_entity` as `"name"`; `std_map` (temp table) gets a `name` column.
2. In-place batches have `kind = 'in_place'` (as the tests require) and also carry the ID and status mapping; open-batch and previous-key lookups read both kinds.
3. One UPDATE per chunk sets ID, status and the bound column (atomic per row). History comes first: inside one source transaction the chunk's rows are selected `FOR UPDATE OF t` (keeps them from changing), history is committed in stdwork, then the UPDATE runs and the source commits. History insert is `ON CONFLICT DO NOTHING`, so a re-run chunk adds nothing.
4. A rule with 2 or more names passes to the next rule (plan: "no rule yields exactly one"); the test generator avoids the sets where this matters. Organization and technology rules match on `source_kind` alone (`gleif_legal`, `ror_display`, `linguist_name`, `onet_software_name`); only the "other types" rule checks `name_type = 'common'`, `trusted` and `lang`. Only current (`valid_to IS NULL`), global (`scope_binding_id IS NULL`) names count. Two rows with the same text are one name.
5. `inplace_skipped_no_unique_english` counts mapping keys (a raw spelling plus its context) that are `resolved` + `exact` and have no unique name; it goes into the `writeback.apply` event payload (plan) and the printed line.
6. Names are chosen for the survivor entity (after merges), the ID that is written.
7. `apply` refuses before any DDL when `in_place_reason` finds a reason (no row key: the #128 message, other reasons: a fix message), exit 1.
8. A resumed batch keeps the kind it started with. Known limit: once a value is replaced, a later apply cannot refresh that row's ID or status by raw value (the value is now the name).

## Red team

### STATE (round 3, 2026-12-08)

- Done: round 3 at `83fd0cf`. All round-1/round-2 S11 rows hold on their exact reproductions
  (RT-2, RT-3, RT-9, RT-10 PASS; byte-level, own SQL); RT-8 CLOSED by measurement (P3-S07 F2
  supersedes a stale in-place batch: `failed` + new `id_status` batch, names not written on
  resume); RT-13 stays LIMIT (measured). 5 new probes on the fix regions all PASS; the forged
  history-shape route is blocked by the D35 append-only trigger. Step suite 9 passed (mine),
  clean clone same. Guards 7/8: only `check_test_quality` fails, on three assert-less tests
  committed by sibling `f2bdda7 TEST P1-S03` (not this step; logged twice in
  `redteam/raw/guards-cloud-run1/2.log`). Report in `REDTEAM.md` (`## Round 3`), probes and
  raw outputs in `redteam/`. Graphs not used (E1): two small known files read directly.
- Next: nothing for the red team unless the lead sends a round 4; RT-13 and the P1-S03 guard
  red are for the lead/HANDOFF ("Known guard limits": RT-4, RT-13).
