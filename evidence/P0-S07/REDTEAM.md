# P0-S07 red team, round 3

Verifier: the same Sonnet agent as rounds 1 and 2 (#162). Scope (60-cloud-run.md §4 step 5): a re-check of the round-2 FAIL S07-R2-1 only. Round 2 is in `redteam/rounds.md`.
Code under test: `d509a2e` (`src/` unchanged since the fix `a55e814`, "name the cause of a NUL byte in an id"), detached worktree outside the repository. `isic4` and `isco08` were fetched again with `std refdata fetch` into a scratch `STD_DATA_DIR` (the round-2 scratch data was gone).
Script: `redteam/attacks_test_rt_r2.py.txt`, unchanged, selected with `-k N1` (seed 777). Raw output: `redteam/attacks_r3.log`.
Graphs (#164): not used (one changed expression in `stage.py`, read as a diff).

**Result: 1 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 0 DEFERRED**

| ID | Attack and command | Expected | Observed | Verdict |
|---|---|---|---|---|
| S07-R2-1 | `test_N1_nul_variants[cip-title]` and `[cip-code]` (a NUL in an `external_id`, family code `a\x00`), `test_N1b_nul_in_other_loaders` (NUL in an ISIC 4 title and an ISCO-08 title of the real files, sums rewritten); the log is searched for `None None None`; the unit tests of `stage.py` re-run | a rejection that names the cause; no `None None None`; status `rejected`, no staging table, the corrected file loads under the same version | cip-code: rc=1 `rejected: the database cannot store a value of the release files (PostgreSQL text fields cannot contain NUL (0x00) bytes). Fix: fetch the release again as a new version; ...`, `status=rejected stage=[] concepts=0`, fixed file `rc=0 status=active concepts=24`. cip-title: rc=1 `(unsupported Unicode escape sequence \u0000 cannot be converted to text. JSON data ...)`, fixed `rc=0 active concepts=22`. isic4 and isco08: rc=1 `status=rejected stage=[]`, `\u0000` message. `grep -c "None None None"` on the log: 0. `3 passed`; `tests/unit/test_refdata_stage.py` 35 passed | PASS |
