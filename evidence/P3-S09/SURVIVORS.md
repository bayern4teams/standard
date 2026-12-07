# P3-S09 survivors (Q5 deep gate rerun, 2026-12-08)

Deep-profile rerun; gate FAIL. ops/backup.py kill_rate 0.1311 < 0.75: 97 killed, 17
survived, 626 no-tests. The no-tests mass dominates the denominator: most of backup.py
is reached only by whole-store subprocess tests (std ops backup / restore-test run a
compose stack and a throwaway container; T01/T02/T04 are not M per MUTATE.txt) or by
tests/unit/test_ops_backup.py paths whose known-broken prune fixture fails (see
progress.md, Red team round 3 note). Killed-vs-survived alone would be 97/114 = 0.851.
backup.py is not core (02 §2); file provided per Q5 for the lead's survivor-class triage
(selection-first vs in-process rule tests; the no-tests group is a coverage hole to
report, not to explain away). Recorded FAIL: no code or test change in this rerun.

Surviving mutant numbers per function (prefix `standard.ops.backup.x`):

- `_prune__mutmut_`: 3, 5, 16, 17, 19, 20, 30, 35, 36, 52, 53, 54
- `_sums__mutmut_`: 2, 7
- `_made_by_tool__mutmut_`: 1
- `_retention__mutmut_`: 15
- `_sha256_of__mutmut_`: 9
