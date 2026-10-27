# P0-S03 red team, round 3 (re-check only)

Scope: the one round 2 FAIL, Own-R2-3 (the NUL unit test did not cover a NUL in a non-last part). Fix: `569bda6` (`tests/unit/test_ident.py` only). Rounds 1 and 2 are in `redteam/rounds.md`. Own-2 stays OWNER, not re-run.

Graphs (#164): not used; a 3-line test change, read as a raw file.

Environment: detached worktree at `2aa60d5` with local cherry-picks of `6bf16b9` and `569bda6` (the P0-S03 content of the head without the interleaved P0-S07 work and without the owner commit `8fe8633` that trips `check_contract_untouched`, which is not a P0-S03 file).

**Result: 2 PASS, 0 FAIL, 0 LIMIT, 1 OWNER, 0 DEFERRED**

Summary: 2 pass, 0 fail, 0 limit, 1 owner, 0 deferred.

| ID | Attack | Verdict | Raw output |
|---|---|---|---|
| Own-R2-3 re-check | The three mutants of `pg_ident` in `src/standard/db/ident.py` against `tests/unit/test_ident.py`: NUL checked in the last part only (the round 2 survivor), in the first part only, and in the first or last part (the middle part unchecked) | PASS | All three: `FAILED tests/unit/test_ident.py::test_pg_ident_rejects_nul_in_any_part`, `1 failed, 5 passed`. Baseline: `6 passed`. The new cases are `("a\x00b","public")`, `("public","a\x00b","c")`, `("a\x00","public")`; the expected value is the rejection with the message prefix, taken from the plan rule (no NUL becomes SQL), not from output. |
| RT-ALL-01 | `bash scripts/verify.sh --cloud --step P0-S03` myself on the tree described above | PASS | `257 passed, 10 xfailed`, `check_cloud_deferred: OK (0 deferred)`, `check_contract_ran: OK (47 contract tests passed or deferred)`, `norm.py: kill_rate=1.0`, `ident.py: kill_rate=1.0`, `verify.sh: passed` (`redteam/verify_2aa60d5_plus_6bf16b9_569bda6.log`). |
| Own-2 (carried) | `%` in identifiers with bound parameters (round 1) | OWNER | Unchanged: the owner chooses (reject, escape, or a caller rule). See `redteam/rounds.md`. |

## Findings

- No FAIL open. OWNER Own-2 remains.
- Not P0-S03: the branch head fails `verify.sh` at guard `check_contract_untouched` (owner commit `8fe8633`) and the P0-S07 XPASS(strict) failure while P0-S07 is pending.
