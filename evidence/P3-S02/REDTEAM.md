# P3-S02 red team, round 2 (fix commits 6720861 + 48a6f36)

Role: red team (Sonnet). Round 1 is in `evidence/P3-S02/redteam/rounds.md`. Probes: `redteam/test_rt1_p3s02.py` (re-run, 19 tests),
`redteam/test_rt2_p3s02.py` (3 new); raw output in `redteam/raw/` (`probes2a.txt`, `probes2b.txt`, `probes2e.txt`, `reg-*.txt`).
Own SQL is inside the probes (D1). Graphs not used. `verify.sh` not run (narrow round).

**Verdict: round-1 high and medium fixes hold; no new medium/high finding. Regression NOT complete.**

| # | Attack | Result | Evidence |
|---|---|---|---|
| MULTI1 | v1 active, v2 diff (drops 2), v3 = v1 diff | PASS | `d3 ... 0 added, 0 removed, 0 changed`, `v3 rows: {}` |
| GNNOOP1 | GeoNames delta, population-only change of 3 features with alternates | PASS | probe test passed; no diff rows, no version rows |
| ATOM1 | re-run with std_app INSERT revoked | PASS | `after: rows 2 versions 0 counts.diff {removed:2} validated`; old rows kept |
| KILL1 | SIGKILL during 20 000-row re-run | PASS | `rows 20000 (was 20000), versions 20000`; rerun heals |
| CONC1 | 3 concurrent runs | PASS | `exits [0, 0, 0]`, rows 2 |
| MISUSE1/DBAD1 | `--delta` on cip (no delta), missing deletes file, absent folder, bad checksum | PASS | exit 1 with Fix; status `validated` and stage tables unchanged; no `staged` row left |
| MISUSE2 (new) | `--delta` on an existing validated release, plain diff after | PASS | `validated validated, diff rows 2, plain exit 0` |
| GLRR1 | rr-only LEI (rr delta names an LEI absent from lei2 delta) | PASS | `OLJBEPYZ...: changed, relations.added parent` listed |
| GLCLR1 | cleared attribute + INACTIVE relation, full vs delta | PASS | full and delta list the same two LEIs, same details |
| GLFD1 | full vs delta of the same change | PASS (probe too strict) | content hashes equal; only `added.release_id` differs (expected) |
| PRUNE1 (new) | delta re-run with fewer changes; then re-run with bad checksum | PASS | `run1 3 rows/3 versions, run2 1/1, counts changed 1, run3 exit 1 and rows stay 1` |
| GLSAME2 (new) | identical lei2 record of an LEI with relations + rr row of an unknown LEI | PASS | `0 added, 0 removed, 0 changed {}` |
| RO1, SEED1, RELOAD1, ORDER1, crosswalk diff | owner items | SKIP (per lead) | still fail as in round 1 (`probes2a.txt`) |
| REG p3_s02 | 15 tests | PASS | `15 passed` |
| REG p3_s01 | 16 tests | PASS | `16 passed` |
| REG p0_s11 | 6 tests | PASS | `6 passed` |
| REG p0_s13 | 12 tests | FAIL (environment) | `10 passed, 2 errors`: `refdb_loaded: volume std-test-refdb-d6d985eb exists but its load never finished; ask the owner to remove it (docker volume rm ..., B2)`. T02, T03 did not run. Cause is a half-built cache volume (migration 0010 changed the cache key; a cancelled round-1 run is a candidate), not the diff code. OWNER: remove the volume, then re-run p0_s13. |
| REG p0_s09, p0_s10, p0_s07 | | NOT RUN to completion | queued/running at stop (lead order). Command: `srv-test.sh <tag> -q -p no:randomly tests/contract/p0_s09` (same for p0_s10, p0_s07). Implementer reported `22 passed` for p0_s10/09/07 earlier; not re-checked by me. |
| LIMIT | kill between `ref.commit` and `prune` leaves extra old rows until the next run (documented in `prune`) | LIMIT (not run) | by reading `release/diff.py::diff_release`; counts then disagree with rows until a re-run |

Mutation gate (round 1 test-weakness finding, `MUTATE.txt` lists T02 only): not re-checked.
