# P3-S03 red team, Round 2

Head 46d6d45 (`src/standard/release/impact.py` unchanged since b723ba2). Round 1 is in `redteam/rounds.md`. Scope (lead): the two
round-1 fixes only. `scripts/verify.sh` not re-run (lead named the server test run). Graphs not used (one file, read directly).
Probes ran in server clone B as an untracked test file (removed afterwards, not committed); raw output `redteam/round2-probes.log`.

## Summary

9 pass, 0 fail, 1 limit, 0 owner, 0 deferred.

## Re-run

`srv-test.sh rt2-s03 tests/contract/p3_s03 -q`: `28 passed in 76.88s`, exit 0. `srv-test.sh rt2-s02 tests/contract/p3_s02 -q`:
`15 passed in 47.46s`, exit 0. PASS. (The branch head moved to 46d6d45 between the two runs; no `src/standard/release` change.)

## Attacks

| ID | Attack | Result | Raw excerpt |
|---|---|---|---|
| R2-01 | RT-S03-01: one entity, name text in 3 current rows (`en` 7, `de` 27, `fr` 28) plus a closed `it` row (29); four values, each matched through one row | PASS: item `01.0102`, affected `[1,2,3,4]` (all four, closed row included) | `RT2[A] items [('01.0102','changed',[1, 2, 3, 4],'open')]` |
| R2-02 | Same text on two entities: entity 01.0103 gets a row with the old title of 01.0102; a value is matched through that row | PASS: only the value of 01.0102 is affected, the other entity's value (id 2) is not | `RT2[B] items [('01.0102','changed',[1],'open')] ids {'a': 1, 'y': 2}` |
| R2-03 | RT-S03-02: never-diffed release | PASS (also the fix test): exit 1, message names `std release diff` | `error: ... has no diff, so no impact can be told. Fix: run std release diff ...` |
| R2-04 | A diff that fails on its first write (trigger on `ref.release_diff` raises) | PASS: no marker, 0 diff rows (one transaction), impact refuses | `after failed first diff: [({'rows': 13,...no 'diff' key}, 0)]` then `exit=1 ... has no diff` |
| R2-05 | A re-run of a diff that fails after an earlier good one | PASS: old marker and the 3 old rows both stay (consistent), nothing half-written | `after failed re-run: [({'diff': {'added': 1,...}}, 3)]` |
| R2-06 | Re-diff after impact items exist, then impact again | PASS: exit 0 both times, items unchanged and no duplicate | `items before/after re-diff: [] []` (case had 0 touching); the F case below checks a non-empty item |
| R2-07 | Zero-change release: diff writes `diff: {added:0,changed:0,removed:0}` | PASS: impact exit 0, "0 of 0 diff rows touching" (a real all-clear, the marker is why it is allowed) | `counts {'diff': {'added': 0,...}} diff rows [(0,)]` |
| R2-08 | Marker after a restage: `std refdata load` of the diffed v2 again (RESTAGE sets `counts = '{}'`; 3 old diff rows stay) | PASS: counts lose the `diff` key, impact refuses | `after reload: [({'rows': 13,... no 'diff'}, 3)]` `exit=1 ... has no diff` |
| R2-09 | 4 impact runs plus 1 diff run at the same time, three same-text name rows, then one more impact | PASS: all exit 0, one item with `[1,2,3]`, no duplicate, no error | `RT2[F] items [('01.0102','changed',[1, 2, 3],'open')]` |
| R2-10 | A kill of the diff between its commit and `prune` (P3-S02 `diff.py::prune` runs after the commit) | LIMIT: stale rows of an earlier run stay while the marker is set; this needs the active release or the staged data to change between two diff runs, or a process kill at that moment. Not triggered in the CLI path; not simulated (a re-run of unchanged data has no stale rows). `diff.py` already documents it ("the next run removes them") | code reading only |

No new finding. Round 1 FAILs RT-S03-01 and RT-S03-02 are closed; RT-S03-03 to 05 stay as the lead's accepted lows.
